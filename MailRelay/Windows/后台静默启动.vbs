Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
runtime = scriptDir & "\runtime\pythonw.exe"
If Not fso.FileExists(runtime) Then runtime = "pythonw.exe"
cmd = """" & runtime & """ """ & scriptDir & "\mail_forwarder.py"""
WshShell.CurrentDirectory = scriptDir
WshShell.Run cmd, 0, False
