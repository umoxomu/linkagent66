Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
base = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = base
' 0 = 隐藏窗口，False = 不等待退出
sh.Run "cmd /c python studio\app.py --port 8899", 0, False