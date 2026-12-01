#include "injector.h"

#include <windows.h>

#include <cstdint>
#include <string>
#include <vector>

namespace {

// Written back by the remote stub so the host can tell "the stub ran and the
// load failed" apart from "the stub never ran".  Also makes an accidental
// return value of 0 unambiguous.
constexpr uint32_t kStubMagic = 0x51544331; // 'QTC1'

// Result header the stub fills in.  The DLL path is copied in right after it,
// so one allocation carries both.
struct RemoteResult {
    uint64_t module;   // HMODULE returned by LoadLibraryExW (0 on failure)
    uint32_t error;    // GetLastError() captured in the target
    uint32_t reserved; // keeps the path that follows 2-byte aligned
};
static_assert(sizeof(RemoteResult) == 16, "the stub hardcodes these offsets");

std::string win32ErrorText(DWORD code)
{
    switch (code) {
    case 5:
        return "5 (ERROR_ACCESS_DENIED)";
    case 126:
        return "126 (ERROR_MOD_NOT_FOUND: a dependency of the injected "
               "library could not be resolved -- see the artifact's lib "
               "directory)";
    case 127:
        return "127 (ERROR_PROC_NOT_FOUND: a module was found but does not "
               "export an expected entry point)";
    case 193:
        return "193 (ERROR_BAD_EXE_FORMAT: the library was built for a "
               "different architecture than the target)";
    case 1114:
        return "1114 (ERROR_DLL_INIT_FAILED: the library's DllMain returned "
               "FALSE)";
    default:
        return std::to_string(code);
    }
}

std::string lastErrorText()
{
    return "Win32 error " + win32ErrorText(GetLastError());
}

void pushByte(std::vector<uint8_t>& code, uint8_t value)
{
    code.push_back(value);
}

void pushUint32(std::vector<uint8_t>& code, uint32_t value)
{
    const auto* raw = reinterpret_cast<const uint8_t*>(&value);
    code.insert(code.end(), raw, raw + sizeof(value));
}

#ifdef _WIN64
void pushUint64(std::vector<uint8_t>& code, uint64_t value)
{
    const auto* raw = reinterpret_cast<const uint8_t*>(&value);
    code.insert(code.end(), raw, raw + sizeof(value));
}
#endif

#ifdef _WIN64
// x64: LoadLibraryExW(path, nullptr, LOAD_WITH_ALTERED_SEARCH_PATH) followed by
// a GetLastError() snapshot into the shared result header.
//
// CreateRemoteThread only passes a single argument, so LoadLibraryExW cannot be
// used as the thread entry point directly (it takes three).  The stub spells
// the call out with absolute addresses instead of relying on RIP-relative
// displacement.
std::vector<uint8_t> buildStub(uint64_t loadLibraryEx, uint64_t getLastError,
                               uint64_t path, uint64_t result)
{
    std::vector<uint8_t> code;
    // sub rsp, 28h -- 32 bytes of shadow space plus 8 to restore the 16-byte
    // alignment the ABI requires before a call.
    const uint8_t prologue[] = {0x48, 0x83, 0xEC, 0x28};
    code.insert(code.end(), prologue, prologue + sizeof(prologue));
    pushByte(code, 0x48); pushByte(code, 0xB8);          // mov rax, fn
    pushUint64(code, loadLibraryEx);
    pushByte(code, 0x48); pushByte(code, 0xB9);          // mov rcx, path
    pushUint64(code, path);
    pushByte(code, 0x31); pushByte(code, 0xD2);          // xor edx, edx
    pushByte(code, 0x41); pushByte(code, 0xB8);          // mov r8d, flags
    pushUint32(code, 0x00000008);                        // LOAD_WITH_ALTERED_SEARCH_PATH
    pushByte(code, 0xFF); pushByte(code, 0xD0);          // call rax
    // r11 is caller-saved, so using it here (rather than rbx) leaves every
    // nonvolatile register intact for the thread-start frame we return into.
    pushByte(code, 0x49); pushByte(code, 0xBB);          // mov r11, result
    pushUint64(code, result);
    pushByte(code, 0x49); pushByte(code, 0x89);
    pushByte(code, 0x03);                                // mov [r11], rax
    pushByte(code, 0x48); pushByte(code, 0xB8);          // mov rax, fn
    pushUint64(code, getLastError);
    pushByte(code, 0xFF); pushByte(code, 0xD0);          // call rax
    pushByte(code, 0x49); pushByte(code, 0xBB);          // mov r11, result
    pushUint64(code, result);
    pushByte(code, 0x41); pushByte(code, 0x89);
    pushByte(code, 0x43); pushByte(code, 0x08);          // mov [r11+8], eax
    const uint8_t epilogue[] = {0x48, 0x83, 0xC4, 0x28}; // add rsp, 28h
    code.insert(code.end(), epilogue, epilogue + sizeof(epilogue));
    pushByte(code, 0xB8); pushUint32(code, kStubMagic);  // mov eax, 'QTC1'
    pushByte(code, 0xC3);                                // ret
    return code;
}
#else
// x86: stdcall, so the three arguments are pushed right to left and the callee
// pops them.
std::vector<uint8_t> buildStub(uint32_t loadLibraryEx, uint32_t getLastError,
                               uint32_t path, uint32_t result)
{
    std::vector<uint8_t> code;
    pushByte(code, 0x6A); pushByte(code, 0x08);          // push 8
    pushByte(code, 0x6A); pushByte(code, 0x00);          // push 0
    pushByte(code, 0x68); pushUint32(code, path);        // push path
    pushByte(code, 0xB8); pushUint32(code, loadLibraryEx); // mov eax, fn
    pushByte(code, 0xFF); pushByte(code, 0xD0);          // call eax
    pushByte(code, 0xA3); pushUint32(code, result);      // mov [result], eax
    pushByte(code, 0xB8); pushUint32(code, getLastError); // mov eax, fn
    pushByte(code, 0xFF); pushByte(code, 0xD0);          // call eax
    pushByte(code, 0xA3); pushUint32(code, result + 8);  // mov [result+8], eax
    pushByte(code, 0xB8); pushUint32(code, kStubMagic);  // mov eax, 'QTC1'
    pushByte(code, 0xC3);                                // ret
    return code;
}
#endif

// A 32-bit target cannot be driven from a 64-bit injector: the kernel32 entry
// points the stub embeds are the injector's, and those addresses are not the
// ones the 32-bit target would call.  Report it instead of failing obscurely.
bool bitnessMatches(HANDLE process, std::string& error)
{
#ifdef _WIN64
    BOOL wow64 = FALSE;
    if (IsWow64Process(process, &wow64) && wow64) {
        error = "the target is a 32-bit (WOW64) process; this injector is "
                "64-bit. Build a 32-bit artifact for it";
        return false;
    }
#else
    (void)process;
#endif
    (void)error;
    return true;
}

struct RemoteBlock {
    void* data = nullptr;
    void* code = nullptr;
    bool ok() const { return data != nullptr && code != nullptr; }
};

void releaseBlock(HANDLE process, RemoteBlock& block)
{
    if (block.code)
        VirtualFreeEx(process, block.code, 0, MEM_RELEASE);
    if (block.data)
        VirtualFreeEx(process, block.data, 0, MEM_RELEASE);
    block = RemoteBlock{};
}

bool allocateBlock(HANDLE process, const std::wstring& path, RemoteBlock& block,
                   std::string& error)
{
    const SIZE_T pathBytes = (path.size() + 1) * sizeof(wchar_t);
    block.data = VirtualAllocEx(process, nullptr, sizeof(RemoteResult) + pathBytes,
                                MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!block.data) {
        error = "VirtualAllocEx failed: " + lastErrorText();
        return false;
    }
    auto* destination = static_cast<uint8_t*>(block.data) + sizeof(RemoteResult);
    if (!WriteProcessMemory(process, destination, path.c_str(), pathBytes,
                            nullptr)) {
        error = "WriteProcessMemory failed: " + lastErrorText();
        releaseBlock(process, block);
        return false;
    }
    return true;
}

} // namespace

InjectResult injectLibrary(int pid, const fs::path& lib_path)
{
    const std::wstring path = fs::absolute(lib_path).wstring();
    HANDLE process = OpenProcess(PROCESS_ALL_ACCESS, FALSE, DWORD(pid));
    if (!process)
        return {false, "OpenProcess failed: " + lastErrorText()};
    if (!std::filesystem::is_regular_file(lib_path)) {
        CloseHandle(process);
        return {false, "library not found: " + fs::absolute(lib_path).string()};
    }

    std::string error;
    if (!bitnessMatches(process, error)) {
        CloseHandle(process);
        return {false, error};
    }

    RemoteBlock block;
    if (!allocateBlock(process, path, block, error)) {
        CloseHandle(process);
        return {false, error};
    }

    HMODULE kernel = GetModuleHandleW(L"kernel32.dll");
    const FARPROC loadLibraryEx =
        kernel ? GetProcAddress(kernel, "LoadLibraryExW") : nullptr;
    const FARPROC getLastError =
        kernel ? GetProcAddress(kernel, "GetLastError") : nullptr;
    if (!loadLibraryEx || !getLastError) {
        releaseBlock(process, block);
        CloseHandle(process);
        return {false, "LoadLibraryExW/GetLastError not found in kernel32"};
    }

    const auto dataAddress = reinterpret_cast<uintptr_t>(block.data);
    const std::vector<uint8_t> stub = buildStub(
        reinterpret_cast<uintptr_t>(loadLibraryEx),
        reinterpret_cast<uintptr_t>(getLastError),
        dataAddress + sizeof(RemoteResult), dataAddress);

    block.code = VirtualAllocEx(process, nullptr, stub.size() + 16,
                                MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!block.code) {
        error = "VirtualAllocEx for the loader stub failed: " + lastErrorText();
        releaseBlock(process, block);
        CloseHandle(process);
        return {false, error};
    }
    if (!WriteProcessMemory(process, block.code, stub.data(), stub.size(),
                            nullptr)) {
        error = "WriteProcessMemory for the loader stub failed: "
                + lastErrorText();
        releaseBlock(process, block);
        CloseHandle(process);
        return {false, error};
    }
    DWORD previousProtection = 0;
    if (!VirtualProtectEx(process, block.code, stub.size(), PAGE_EXECUTE_READ,
                          &previousProtection)) {
        error = "VirtualProtectEx failed: " + lastErrorText();
        releaseBlock(process, block);
        CloseHandle(process);
        return {false, error};
    }

    HANDLE thread = CreateRemoteThread(
        process, nullptr, 0,
        reinterpret_cast<LPTHREAD_START_ROUTINE>(block.code), nullptr, 0,
        nullptr);
    if (!thread) {
        error = "CreateRemoteThread failed: " + lastErrorText();
        releaseBlock(process, block);
        CloseHandle(process);
        return {false, error};
    }
    const DWORD wait = WaitForSingleObject(thread, 15000);
    if (wait != WAIT_OBJECT_0) {
        CloseHandle(thread);
        // Deliberately do not free the blocks here: the thread may still be
        // inside the stub, and unmapping its code under it would crash the
        // target. One leaked page is bounded, and a restart reclaims it.
        CloseHandle(process);
        return {false, wait == WAIT_TIMEOUT
                           ? "remote loader stub timed out"
                           : "remote loader stub wait failed: "
                                 + win32ErrorText(GetLastError())};
    }
    DWORD exitCode = 0;
    GetExitCodeThread(thread, &exitCode);
    CloseHandle(thread);

    RemoteResult result{};
    const bool read = ReadProcessMemory(process, block.data, &result,
                                        sizeof(result), nullptr) != FALSE;
    releaseBlock(process, block);

    if (!read) {
        CloseHandle(process);
        return {false, "cannot read the loader result from the target: "
                           + lastErrorText()};
    }
    if (exitCode != kStubMagic) {
        CloseHandle(process);
        return {false, "the remote loader stub did not run (thread exit code "
                       + std::to_string(exitCode) + ")"};
    }
    CloseHandle(process);
    if (result.module == 0)
        return {false, "target LoadLibraryExW returned NULL: Win32 error "
                           + win32ErrorText(result.error)};
    return {true, {}};
}
