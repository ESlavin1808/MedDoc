' MedDoc — скрытый запуск без консоли
' Запускает standalone.py, который поднимает сервер и открывает окно

Dim shell, fso, pythonExe, scriptPath, cmd

Set fso = CreateObject("Scripting.FileSystemObject")
scriptPath = fso.GetParentFolderName(WScript.ScriptFullName) & "\standalone.py"
Set fso = Nothing

' Пробуем venv в папке проекта
Dim venvPath
venvPath = fso.GetParentFolderName(WScript.ScriptFullName) & "\.venv\Scripts\python.exe"
If fso.FileExists(venvPath) Then
    pythonExe = venvPath
Else
    pythonExe = "python"
End If

Set shell = CreateObject("WScript.Shell")
cmd = """" & pythonExe & """ """ & scriptPath & """"

' 0 = скрытое окно, True = ждать завершения
On Error Resume Next
shell.Run cmd, 0, True

If Err.Number <> 0 Then
    On Error GoTo 0
    ' Fallback: системный Python
    pythonExe = "C:\Program Files\Python311\python.exe"
    cmd = """" & pythonExe & """ """ & scriptPath & """"
    shell.Run cmd, 0, True
End If
On Error GoTo 0

Set shell = Nothing
