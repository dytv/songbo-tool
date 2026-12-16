/*
 * 送播工具 无窗口启动器
 *
 * 作用：双击本 exe 后，静默拉起同目录下的 python\pythonw.exe 运行 送播工具.py，
 *      全程不创建任何控制台窗口（GUI 子系统 + CREATE_NO_WINDOW）。
 * 找不到文件时弹窗提示，不会一闪而过。
 */

#include <windows.h>

/* 主程序文件名：送播工具.py（用码点写，避免源码编码问题） */
static const WCHAR kMainPy[] = {
    0x9001, 0x64AD, 0x5DE5, 0x5177, 0x002E, 0x0070, 0x0079, 0x0000
};

static void join(WCHAR *dst, const WCHAR *a, const WCHAR *b)
{
    lstrcpyW(dst, a);
    lstrcatW(dst, b);
}

int WINAPI WinMain(HINSTANCE hInst, HINSTANCE hPrev, LPSTR lpCmd, int nShow)
{
    WCHAR dir[MAX_PATH];
    WCHAR py[MAX_PATH];
    WCHAR app[MAX_PATH];
    WCHAR cmd[MAX_PATH * 2 + 8];
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    int i;

    (void)hInst; (void)hPrev; (void)lpCmd; (void)nShow;

    if (GetModuleFileNameW(NULL, dir, MAX_PATH) == 0) {
        return 1;
    }
    /* 截到所在目录 */
    for (i = lstrlenW(dir) - 1; i >= 0; i--) {
        if (dir[i] == L'\\' || dir[i] == L'/') {
            dir[i] = 0;
            break;
        }
    }

    join(py,  dir, L"\\python\\pythonw.exe");
    join(app, dir, L"\\");
    lstrcatW(app, kMainPy);

    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL,
            L"Can not find python\\pythonw.exe\n\n"
            L"The green package is incomplete. Please extract the whole folder.",
            L"Songbo Tool", MB_OK | MB_ICONERROR);
        return 1;
    }
    if (GetFileAttributesW(app) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL,
            L"Can not find the main script next to this launcher.\n\n"
            L"Please extract the whole green package folder.",
            L"Songbo Tool", MB_OK | MB_ICONERROR);
        return 1;
    }

    /* "pythonw.exe" "送播工具.py" */
    lstrcpyW(cmd, L"\"");
    lstrcatW(cmd, py);
    lstrcatW(cmd, L"\" \"");
    lstrcatW(cmd, app);
    lstrcatW(cmd, L"\"");

    SetCurrentDirectoryW(dir);

    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));

    if (!CreateProcessW(py, cmd, NULL, NULL, FALSE,
                        CREATE_NO_WINDOW, NULL, dir, &si, &pi)) {
        MessageBoxW(NULL,
            L"Failed to start the program.\n\n"
            L"Please make sure the folder is fully extracted and try again.",
            L"Songbo Tool", MB_OK | MB_ICONERROR);
        return 1;
    }

    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
