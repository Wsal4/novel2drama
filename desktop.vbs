' Novel2Drama 桌面管理端启动器：双击本文件即可（无控制台黑框）
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = base
sh.Run "pythonw.exe desktop.pyw", 0, False
