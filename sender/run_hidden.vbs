' Starts the WhatsApp lead sender with NO black window. Double-click it any time (a second copy just exits).
' The WhatsApp (Chrome) window still opens: leave it open, minimising it is fine. If it gets closed, the
' sender opens it again within about a minute.
Set fso = CreateObject("Scripting.FileSystemObject")
folder = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = folder
sh.Run "cmd /c """ & folder & "\sender_loop.bat""", 0, False
