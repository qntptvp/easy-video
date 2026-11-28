' Start (or open) easy-video without any console window: used by the desktop shortcuts that
' scripts\install-shortcut.ps1 creates.
'   wscript scripts\launch.vbs            start the app, or open it if it already runs
'   wscript scripts\launch.vbs stop       stop it
'   extra words are passed on to start.ps1 (e.g. -NoDocker)
Option Explicit
Dim fso, shell, dir, script, args, i
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
script = "start.ps1"
args = ""
For i = 0 To WScript.Arguments.Count - 1
    If LCase(WScript.Arguments(i)) = "stop" Then
        script = "stop.ps1"
    Else
        args = args & " " & WScript.Arguments(i)
    End If
Next
' 0 = hidden window, False = do not wait
shell.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & _
    dir & "\" & script & """ -Quiet" & args, 0, False
