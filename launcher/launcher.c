/*
 * 送播工具 无窗口启动器 v2
 *  GUI 子系统，不出现控制台黑框；用 python.exe + CREATE_NO_WINDOW 启动，
 *  把 stdout/stderr 重定向到 启动日志.txt；失败时弹窗给出退出码与日志末尾。
 */
#include <windows.h>
#ifndef CP_UTF8
#define CP_UTF8 65001
#endif
int WINAPI MultiByteToWideChar(unsigned int, unsigned long, const char *, int, wchar_t *, int);
int WINAPI WideCharToMultiByte(unsigned int, unsigned long, const wchar_t *, int, char *, int, const char *, int *);

static const WCHAR kMainPy[] = { 0x9001, 0x64AD, 0x5DE5, 0x5177, 0x002E, 0x0070, 0x0079, 0x0000 };
static const WCHAR kAppTitle[] = { 0x9001, 0x64AD, 0x5DE5, 0x5177, 0x0000 };
static const WCHAR MSG_NO_PY[] = { 0x542F, 0x52A8, 0x5931, 0x8D25, 0xFF1A, 0x7F3A, 0x5C11, 0x0020, 0x0070, 0x0079, 0x0074, 0x0068, 0x006F, 0x006E, 0x0020, 0x8FD0, 0x884C, 0x6587, 0x4EF6, 0x3002, 0x000A, 0x000A, 0x8BF7, 0x628A, 0x538B, 0x7F29, 0x5305, 0x91CC, 0x7684, 0x6574, 0x4E2A, 0x6587, 0x4EF6, 0x5939, 0x5B8C, 0x6574, 0x89E3, 0x538B, 0x540E, 0xFF0C, 0x518D, 0x53CC, 0x51FB, 0x672C, 0x7A0B, 0x5E8F, 0x3002, 0x0000 };
static const WCHAR MSG_NO_APP[] = { 0x542F, 0x52A8, 0x5931, 0x8D25, 0xFF1A, 0x7F3A, 0x5C11, 0x4E3B, 0x7A0B, 0x5E8F, 0x6587, 0x4EF6, 0xFF08, 0x9001, 0x64AD, 0x5DE5, 0x5177, 0x002E, 0x0070, 0x0079, 0xFF09, 0x3002, 0x000A, 0x000A, 0x8BF7, 0x628A, 0x538B, 0x7F29, 0x5305, 0x91CC, 0x7684, 0x6574, 0x4E2A, 0x6587, 0x4EF6, 0x5939, 0x5B8C, 0x6574, 0x89E3, 0x538B, 0x540E, 0x518D, 0x8FD0, 0x884C, 0x3002, 0x0000 };
static const WCHAR MSG_NO_UCRT[] = { 0x542F, 0x52A8, 0x5931, 0x8D25, 0xFF1A, 0x672C, 0x673A, 0x7F3A, 0x5C11, 0x300C, 0x901A, 0x7528, 0x0020, 0x0043, 0x0020, 0x8FD0, 0x884C, 0x5E93, 0x300D, 0x0028, 0x0055, 0x0043, 0x0052, 0x0054, 0x0029, 0x3002, 0x000A, 0x000A, 0x0057, 0x0069, 0x006E, 0x0064, 0x006F, 0x0077, 0x0073, 0x0020, 0x0053, 0x0065, 0x0072, 0x0076, 0x0065, 0x0072, 0x0020, 0x0032, 0x0030, 0x0030, 0x0038, 0x0020, 0x0052, 0x0032, 0x0020, 0x002F, 0x0020, 0x0057, 0x0069, 0x006E, 0x0064, 0x006F, 0x0077, 0x0073, 0x0020, 0x0037, 0x0020, 0x9700, 0x8981, 0x5148, 0x88C5, 0x4E00, 0x6B21, 0x7CFB, 0x7EDF, 0x8865, 0x4E01, 0x0020, 0x004B, 0x0042, 0x0032, 0x0039, 0x0039, 0x0039, 0x0032, 0x0032, 0x0036, 0x000A, 0xFF08, 0x5373, 0x0020, 0x0056, 0x0043, 0x002B, 0x002B, 0x0020, 0x0032, 0x0030, 0x0031, 0x0035, 0x0020, 0x8FD0, 0x884C, 0x5E93, 0x0020, 0x0076, 0x0063, 0x005F, 0x0072, 0x0065, 0x0064, 0x0069, 0x0073, 0x0074, 0x002E, 0x0078, 0x0036, 0x0034, 0x002E, 0x0065, 0x0078, 0x0065, 0xFF0C, 0x88C5, 0x5B8C, 0x53EF, 0x80FD, 0x9700, 0x8981, 0x91CD, 0x542F, 0xFF09, 0x3002, 0x000A, 0x000A, 0x8FD9, 0x662F, 0x7CFB, 0x7EDF, 0x7EC4, 0x4EF6, 0x7F3A, 0x5931, 0xFF0C, 0x4E0D, 0x662F, 0x7A0B, 0x5E8F, 0x672C, 0x8EAB, 0x7684, 0x95EE, 0x9898, 0xFF1B, 0x88C5, 0x597D, 0x540E, 0x672C, 0x7A0B, 0x5E8F, 0x7167, 0x65E7, 0x7EFF, 0x8272, 0x8FD0, 0x884C, 0x3002, 0x0000 };
static const WCHAR MSG_PREFLIGHT[] = { 0x542F, 0x52A8, 0x5931, 0x8D25, 0xFF1A, 0x0050, 0x0079, 0x0074, 0x0068, 0x006F, 0x006E, 0x0020, 0x8FD0, 0x884C, 0x73AF, 0x5883, 0x5728, 0x672C, 0x673A, 0x65E0, 0x6CD5, 0x542F, 0x52A8, 0x3002, 0x000A, 0x000A, 0x9000, 0x51FA, 0x7801, 0xFF1A, 0x0030, 0x0078, 0x0025, 0x0030, 0x0038, 0x0058, 0x000A, 0x000A, 0x5E38, 0x89C1, 0x539F, 0x56E0, 0xFF1A, 0x7F3A, 0x5C11, 0x0020, 0x004B, 0x0042, 0x0032, 0x0039, 0x0039, 0x0039, 0x0032, 0x0032, 0x0036, 0x0020, 0x8865, 0x4E01, 0xFF0C, 0x6216, 0x0020, 0x0070, 0x0079, 0x0074, 0x0068, 0x006F, 0x006E, 0x0020, 0x76EE, 0x5F55, 0x88AB, 0x6740, 0x6BD2, 0x8F6F, 0x4EF6, 0x6E05, 0x7406, 0x3002, 0x000A, 0x000A, 0x65E5, 0x5FD7, 0xFF1A, 0x000A, 0x0025, 0x0073, 0x0000 };
static const WCHAR MSG_CRASH[] = { 0x542F, 0x52A8, 0x5931, 0x8D25, 0xFF1A, 0x7A0B, 0x5E8F, 0x542F, 0x52A8, 0x540E, 0x7ACB, 0x5373, 0x9000, 0x51FA, 0x3002, 0x000A, 0x000A, 0x9000, 0x51FA, 0x7801, 0xFF1A, 0x0030, 0x0078, 0x0025, 0x0030, 0x0038, 0x0058, 0x000A, 0x000A, 0x65E5, 0x5FD7, 0x672B, 0x5C3E, 0xFF1A, 0x000A, 0x0025, 0x0073, 0x0000 };

static WCHAR g_dir[MAX_PATH];

static void joinp(WCHAR *dst, const WCHAR *a, const WCHAR *b)
{
    lstrcpyW(dst, a);
    lstrcatW(dst, b);
}

static void read_tail(const WCHAR *path, WCHAR *out, int outcap)
{
    HANDLE h;
    DWORD sz, got = 0, i, start = 0;
    static char buf[8192];
    WCHAR *wbuf;
    int wlen;

    out[0] = 0;
    h = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                    NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE)
        return;
    sz = GetFileSize(h, NULL);
    if (sz == INVALID_FILE_SIZE || sz == 0) {
        CloseHandle(h);
        return;
    }
    if (sz > sizeof(buf) - 16)
        SetFilePointer(h, (LONG)(sz - (sizeof(buf) - 16)), NULL, FILE_BEGIN);
    else
        SetFilePointer(h, 0, NULL, FILE_BEGIN);
    ReadFile(h, buf, sizeof(buf) - 1, &got, NULL);
    CloseHandle(h);
    buf[got] = 0;

    if (sz > sizeof(buf) - 16) {
        for (i = 0; i < got; i++) {
            if (buf[i] == '\n') { start = i + 1; break; }
        }
    }
    if (got <= start)
        return;

    wbuf = (WCHAR *)LocalAlloc(LPTR, (got - start) * 2 + 8);
    if (!wbuf)
        return;
    wlen = MultiByteToWideChar(CP_UTF8, 0, buf + start, (int)(got - start), wbuf, (int)(got - start) + 1);
    if (wlen > 0) {
        wbuf[wlen] = 0;
        lstrcpynW(out, wbuf, outcap);
    }
    LocalFree(wbuf);
}

static DWORD run_capture(const WCHAR *exe, const WCHAR *cmdline, const WCHAR *cwd,
                         const WCHAR *logpath)
{
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    SECURITY_ATTRIBUTES sa;
    HANDLE hLog, hNul;
    DWORD code = 0xFFFFFFFF;
    WCHAR *cmd;

    sa.nLength = sizeof(sa);
    sa.lpSecurityDescriptor = NULL;
    sa.bInheritHandle = TRUE;

    hLog = CreateFileW(logpath, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                       &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (hLog == INVALID_HANDLE_VALUE)
        return 0xFFFFFFFE;
    hNul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                       &sa, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);

    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    si.hStdOutput = hLog;
    si.hStdError = hLog;
    si.hStdInput = hNul;
    ZeroMemory(&pi, sizeof(pi));

    cmd = (WCHAR *)LocalAlloc(LPTR, (lstrlenW(cmdline) + 2) * 2);
    if (!cmd) {
        CloseHandle(hLog);
        if (hNul != INVALID_HANDLE_VALUE) CloseHandle(hNul);
        return 0xFFFFFFFD;
    }
    lstrcpyW(cmd, cmdline);

    if (CreateProcessW(exe, cmd, NULL, NULL, TRUE,
                       CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT,
                       NULL, cwd, &si, &pi)) {
        WaitForSingleObject(pi.hProcess, 30000);
        GetExitCodeProcess(pi.hProcess, &code);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    } else {
        code = GetLastError();
    }
    LocalFree(cmd);
    CloseHandle(hLog);
    if (hNul != INVALID_HANDLE_VALUE) CloseHandle(hNul);
    return code;
}

static void fail(const WCHAR *head, DWORD code, const WCHAR *logpath)
{
    WCHAR tail[1300];
    WCHAR msg[3200];
    WCHAR line[MAX_PATH + 96];

    read_tail(logpath, tail, 1200);
    if (tail[0] == 0)
        lstrcpyW(tail, L"(log empty)");
#ifdef TESTMODE
    {
        HANDLE h = CreateFileW(logpath, GENERIC_WRITE, FILE_SHARE_READ, NULL,
                              CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        if (h != INVALID_HANDLE_VALUE) {
            DWORD w;
            char t[2600];
            int n = WideCharToMultiByte(CP_UTF8, 0, tail, -1, t, 2500, NULL, NULL);
            WriteFile(h, "TESTMODE code=", 15, &w, NULL);
            if (n > 1) WriteFile(h, t, (DWORD)(n - 1), &w, NULL);
            CloseHandle(h);
        }
    }
    (void)head; (void)msg; (void)line; (void)code;
#else
    wsprintfW(msg, head, code, tail);
    lstrcatW(msg, L"\n\n");
    wsprintfW(line, L"启动日志：%s", logpath);
    lstrcatW(msg, line);
    lstrcatW(msg, L"\n\n请把该日志文件的内容发给管理员。");
    MessageBoxW(NULL, msg, kAppTitle, MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
#endif
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmd, int nShow)
{
    WCHAR py[MAX_PATH], app[MAX_PATH], logp[MAX_PATH], cmd[MAX_PATH * 3];
    HINSTANCE hUcrt;
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    SECURITY_ATTRIBUTES sa;
    HANDLE hLog, hNul;
    DWORD code, wait;
    int i;

    (void)hInst; (void)hPrev; (void)lpCmd; (void)nShow;

    if (GetModuleFileNameW(NULL, g_dir, MAX_PATH) == 0)
        return 1;
    for (i = lstrlenW(g_dir) - 1; i >= 0; i--) {
        if (g_dir[i] == L'\\' || g_dir[i] == L'/') { g_dir[i] = 0; break; }
    }
    SetCurrentDirectoryW(g_dir);

    joinp(py, g_dir, L"\\python\\python.exe");
    joinp(app, g_dir, L"\\");
    lstrcatW(app, kMainPy);
    joinp(logp, g_dir, L"\\启动日志.txt");

    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL, MSG_NO_PY, kAppTitle, MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
        return 1;
    }
    if (GetFileAttributesW(app) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL, MSG_NO_APP, kAppTitle, MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
        return 1;
    }

    hUcrt = LoadLibraryW(L"api-ms-win-crt-runtime-l1-1-0.dll");
    if (!hUcrt) {
        MessageBoxW(NULL, MSG_NO_UCRT, kAppTitle, MB_OK | MB_ICONERROR | MB_SETFOREGROUND);
        return 1;
    }
    FreeLibrary(hUcrt);

    /* 预检：python.exe -V */
    lstrcpyW(cmd, L"\"");
    lstrcatW(cmd, py);
    lstrcatW(cmd, L"\" -V");
    code = run_capture(py, cmd, g_dir, logp);
    if (code != 0) {
        fail(MSG_PREFLIGHT, code, logp);
        return 1;
    }

    /* 正式启动 */
    lstrcpyW(cmd, L"\"");
    lstrcatW(cmd, py);
    lstrcatW(cmd, L"\" \"");
    lstrcatW(cmd, app);
    lstrcatW(cmd, L"\"");

    sa.nLength = sizeof(sa);
    sa.lpSecurityDescriptor = NULL;
    sa.bInheritHandle = TRUE;
    hLog = CreateFileW(logp, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                       &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    hNul = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                       &sa, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);

    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    si.hStdOutput = hLog;
    si.hStdError = hLog;
    si.hStdInput = hNul;
    ZeroMemory(&pi, sizeof(pi));

    if (!CreateProcessW(py, cmd, NULL, NULL, TRUE,
                        CREATE_NO_WINDOW | CREATE_UNICODE_ENVIRONMENT,
                        NULL, g_dir, &si, &pi)) {
        code = GetLastError();
        if (hLog != INVALID_HANDLE_VALUE) CloseHandle(hLog);
        if (hNul != INVALID_HANDLE_VALUE) CloseHandle(hNul);
        fail(MSG_PREFLIGHT, code, logp);
        return 1;
    }

    wait = WaitForSingleObject(pi.hProcess, 8000);
    if (wait == WAIT_TIMEOUT) {
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
        if (hLog != INVALID_HANDLE_VALUE) CloseHandle(hLog);
        if (hNul != INVALID_HANDLE_VALUE) CloseHandle(hNul);
        return 0;
    }
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    if (hLog != INVALID_HANDLE_VALUE) CloseHandle(hLog);
    if (hNul != INVALID_HANDLE_VALUE) CloseHandle(hNul);
    if (code != 0)
        fail(MSG_CRASH, code, logp);
    return 0;
}
