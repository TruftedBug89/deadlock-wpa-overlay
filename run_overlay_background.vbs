Option Explicit
Dim WshShell, Files
Set WshShell = CreateObject("WScript.Shell")
Set Files = CreateObject("Scripting.FileSystemObject")
WshShell.CurrentDirectory = Files.GetParentFolderName(WScript.ScriptFullName)
WshShell.Run "cmd.exe /d /c .\run_overlay.bat", 0, False
