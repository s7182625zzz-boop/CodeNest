Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
extraArgs = ""
For i = 0 To WScript.Arguments.Count - 1
    extraArgs = extraArgs & " """ & WScript.Arguments(i) & """"
Next
runtime = scriptDir & "\runtime\pythonw.exe"
If Not fso.FileExists(runtime) Then runtime = "pythonw.exe"
cmd = """" & runtime & """ """ & scriptDir & "\app_gui.py""" & extraArgs
WshShell.CurrentDirectory = scriptDir
WshShell.Run cmd, 0, False
