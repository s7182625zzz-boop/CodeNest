@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "LNK=%STARTUP%\MailForwarderBark.lnk"
echo ========================================
echo    多邮箱 Bark 转发 - 开机自启管理
echo ========================================
echo [1] 开启开机自启（后台静默运行，无黑框）
echo [2] 取消开机自启
echo [0] 退出
echo.
set /p CHOICE=请输入数字并回车:
if "%CHOICE%"=="1" (
    powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%LNK%'); $s.TargetPath = 'wscript.exe'; $s.Arguments = '\"%~dp0启动可视化软件.vbs\" --minimized'; $s.WorkingDirectory = '%~dp0'; $s.IconLocation = '%~dp0app_icon.ico'; $s.Save()"
    echo [成功] 已添加到 Windows 开机自启（开机静默驻留右下角托盘）！
) else if "%CHOICE%"=="2" (
    if exist "%LNK%" (
        del /f /q "%LNK%"
        echo [成功] 已取消开机自启。
    ) else (
        echo 当前未设置开机自启。
    )
) else (
    echo 已退出。
)
echo.
pause
