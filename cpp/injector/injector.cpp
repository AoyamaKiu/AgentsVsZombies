// Minimal 32-bit DLL injector for PvZ 1.0.0.1051 EN (popcapgame1.exe).
// Allows 64-bit Python orchestrators to inject/eject 32-bit AvZ2 harness DLLs
// without bitness mismatch.
// Signature check cited from external/AsmVsZombies/tools/injector/src/injector.cpp:127.
// License: GPL-3.0 (see cpp/LICENSE).

#include <Windows.h>
#include <TlHelp32.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cwchar>
#include <string>

namespace {

// Verified PvZ 1.0.0.1051 EN instruction signature (AvZ2 injector.cpp:127).
constexpr uintptr_t kSigAddr = 0x4140c5;
constexpr uint32_t kSigVal = 0x0019b337;
// APvzBase pointer & Hwnd offset (AvZ2 inc/avz_pvz_struct.h:168,180).
constexpr uintptr_t kLawnBaseAddr = 0x6a9ec0;
constexpr uintptr_t kOffHwnd = 0x350;
constexpr DWORD kRemoteTimeoutMs = 15000;

bool IsPvz1051Process(DWORD pid) {
    HANDLE h = OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, FALSE, pid);
    if (!h)
        return false;
    uint32_t sig = 0;
    SIZE_T read = 0;
    BOOL ok = ReadProcessMemory(h, reinterpret_cast<LPCVOID>(kSigAddr), &sig, sizeof(sig), &read);
    CloseHandle(h);
    return ok && read == sizeof(sig) && sig == kSigVal;
}

bool IsPvzAppReady(DWORD pid) {
    HANDLE h = OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, FALSE, pid);
    if (!h)
        return false;
    uint32_t lawn_app = 0;
    uint32_t hwnd = 0;
    SIZE_T read = 0;
    BOOL ok_app = ReadProcessMemory(h, reinterpret_cast<LPCVOID>(kLawnBaseAddr), &lawn_app, sizeof(lawn_app), &read);
    bool ready = false;
    if (ok_app && read == sizeof(lawn_app) && lawn_app != 0) {
        BOOL ok_hwnd = ReadProcessMemory(
            h, reinterpret_cast<LPCVOID>(static_cast<uintptr_t>(lawn_app) + kOffHwnd), &hwnd, sizeof(hwnd), &read);
        ready = ok_hwnd && read == sizeof(hwnd) && hwnd != 0;
    }
    CloseHandle(h);
    return ready;
}

DWORD FindPvzPid() {
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE)
        return 0;
    PROCESSENTRY32W pe{};
    pe.dwSize = sizeof(pe);
    DWORD found = 0;
    if (Process32FirstW(snap, &pe)) {
        do {
            if (_wcsicmp(pe.szExeFile, L"popcapgame1.exe") == 0 && IsPvz1051Process(pe.th32ProcessID)) {
                found = pe.th32ProcessID;
                break;
            }
        } while (Process32NextW(snap, &pe));
    }
    CloseHandle(snap);
    return found;
}

int InjectDll(DWORD pid, const std::wstring& dll_path) {
    DWORD attrs = GetFileAttributesW(dll_path.c_str());
    if (attrs == INVALID_FILE_ATTRIBUTES) {
        std::fprintf(stderr, "ERROR: DLL does not exist\n");
        return 2;
    }

    wchar_t full_path[MAX_PATH];
    DWORD full_len = GetFullPathNameW(dll_path.c_str(), MAX_PATH, full_path, nullptr);
    if (full_len == 0 || full_len >= MAX_PATH) {
        std::fprintf(stderr, "ERROR: failed to resolve full DLL path (err=%lu)\n", GetLastError());
        return 3;
    }

    if (!IsPvz1051Process(pid)) {
        std::fprintf(stderr, "ERROR: pid %lu is not PvZ 1.0.0.1051 EN\n", pid);
        return 4;
    }

    if (!IsPvzAppReady(pid)) {
        std::fprintf(stderr, "ERROR: pid %lu PvZ LawnApp/HWND not initialized yet\n", pid);
        return 4;
    }

    HANDLE proc = OpenProcess(
        PROCESS_CREATE_THREAD | PROCESS_QUERY_INFORMATION |
            PROCESS_VM_OPERATION | PROCESS_VM_WRITE | PROCESS_VM_READ,
        FALSE, pid);
    if (!proc) {
        std::fprintf(stderr, "ERROR: OpenProcess(%lu) failed (err=%lu)\n", pid, GetLastError());
        return 5;
    }

    SIZE_T byte_size = (static_cast<SIZE_T>(full_len) + 1) * sizeof(wchar_t);
    LPVOID remote_mem = VirtualAllocEx(proc, nullptr, byte_size, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!remote_mem) {
        std::fprintf(stderr, "ERROR: VirtualAllocEx failed (err=%lu)\n", GetLastError());
        CloseHandle(proc);
        return 6;
    }

    SIZE_T written = 0;
    if (!WriteProcessMemory(proc, remote_mem, full_path, byte_size, &written) || written != byte_size) {
        std::fprintf(stderr, "ERROR: WriteProcessMemory failed (err=%lu)\n", GetLastError());
        VirtualFreeEx(proc, remote_mem, 0, MEM_RELEASE);
        CloseHandle(proc);
        return 7;
    }

    HMODULE k32 = GetModuleHandleW(L"kernel32.dll");
    auto load_lib = reinterpret_cast<LPTHREAD_START_ROUTINE>(GetProcAddress(k32, "LoadLibraryW"));
    if (!load_lib) {
        std::fprintf(stderr, "ERROR: GetProcAddress(LoadLibraryW) failed\n");
        VirtualFreeEx(proc, remote_mem, 0, MEM_RELEASE);
        CloseHandle(proc);
        return 8;
    }

    HANDLE thread = CreateRemoteThread(proc, nullptr, 0, load_lib, remote_mem, 0, nullptr);
    if (!thread) {
        std::fprintf(stderr, "ERROR: CreateRemoteThread failed (err=%lu)\n", GetLastError());
        VirtualFreeEx(proc, remote_mem, 0, MEM_RELEASE);
        CloseHandle(proc);
        return 9;
    }

    DWORD wait = WaitForSingleObject(thread, kRemoteTimeoutMs);
    DWORD remote_module = 0;
    if (wait != WAIT_OBJECT_0) {
        std::fprintf(stderr, "ERROR: remote LoadLibraryW wait failed (wait=%lu, err=%lu)\n", wait, GetLastError());
        CloseHandle(thread);
        VirtualFreeEx(proc, remote_mem, 0, MEM_RELEASE);
        CloseHandle(proc);
        return 10;
    }

    GetExitCodeThread(thread, &remote_module);
    CloseHandle(thread);
    VirtualFreeEx(proc, remote_mem, 0, MEM_RELEASE);
    CloseHandle(proc);

    if (remote_module == 0) {
        std::fprintf(stderr, "ERROR: LoadLibraryW returned NULL in target pid %lu\n", pid);
        return 11;
    }

    std::printf("OK: injected into pid %lu (module=0x%08lx)\n", pid, remote_module);
    return 0;
}

int EjectDll(DWORD pid, const std::wstring& dll_name) {
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid);
    if (snap == INVALID_HANDLE_VALUE) {
        std::fprintf(stderr, "ERROR: CreateToolhelp32Snapshot failed (err=%lu)\n", GetLastError());
        return 20;
    }

    MODULEENTRY32W me{};
    me.dwSize = sizeof(me);
    BYTE* base = nullptr;
    if (Module32FirstW(snap, &me)) {
        do {
            if (_wcsicmp(me.szModule, dll_name.c_str()) == 0 ||
                _wcsicmp(me.szExePath, dll_name.c_str()) == 0) {
                base = me.modBaseAddr;
                break;
            }
        } while (Module32NextW(snap, &me));
    }
    CloseHandle(snap);

    if (!base) {
        std::printf("OK: module not loaded in pid %lu\n", pid);
        return 0;
    }

    HANDLE proc = OpenProcess(
        PROCESS_CREATE_THREAD | PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION,
        FALSE, pid);
    if (!proc) {
        std::fprintf(stderr, "ERROR: OpenProcess(%lu) failed (err=%lu)\n", pid, GetLastError());
        return 21;
    }

    HMODULE k32 = GetModuleHandleW(L"kernel32.dll");
    auto free_lib = reinterpret_cast<LPTHREAD_START_ROUTINE>(GetProcAddress(k32, "FreeLibrary"));
    HANDLE thread = CreateRemoteThread(proc, nullptr, 0, free_lib, base, 0, nullptr);
    if (!thread) {
        std::fprintf(stderr, "ERROR: CreateRemoteThread(FreeLibrary) failed (err=%lu)\n", GetLastError());
        CloseHandle(proc);
        return 22;
    }

    DWORD wait = WaitForSingleObject(thread, kRemoteTimeoutMs);
    DWORD exit_code = 0;
    if (wait == WAIT_OBJECT_0) {
        GetExitCodeThread(thread, &exit_code);
    }
    CloseHandle(thread);
    CloseHandle(proc);

    if (wait != WAIT_OBJECT_0 || exit_code == 0) {
        std::fprintf(stderr, "ERROR: FreeLibrary failed (wait=%lu, ret=%lu)\n", wait, exit_code);
        return 23;
    }

    std::printf("OK: ejected from pid %lu\n", pid);
    return 0;
}

void PrintUsage() {
    std::fprintf(stderr,
        "Usage:\n"
        "  injector.exe <dll_path> [pid]\n"
        "  injector.exe --eject <dll_name> [pid]\n");
}

} // namespace

int wmain(int argc, wchar_t* argv[]) {
    if (argc < 2) {
        PrintUsage();
        return 1;
    }

    bool eject = false;
    int arg_idx = 1;
    if (wcscmp(argv[1], L"--eject") == 0) {
        eject = true;
        arg_idx = 2;
        if (argc < 3) {
            PrintUsage();
            return 1;
        }
    }

    std::wstring target = argv[arg_idx];
    DWORD pid = 0;
    if (argc > arg_idx + 1) {
        pid = static_cast<DWORD>(wcstoul(argv[arg_idx + 1], nullptr, 10));
    } else {
        pid = FindPvzPid();
    }

    if (pid == 0) {
        std::fprintf(stderr, "ERROR: popcapgame1.exe (PvZ 1.0.0.1051 EN) not found\n");
        return 1;
    }

    return eject ? EjectDll(pid, target) : InjectDll(pid, target);
}
