' Cree sur le Bureau un raccourci vers MedPhysSuivi, avec son logo.
Option Explicit

Dim fichiers, coquille, dossier, racine, raccourci

Set fichiers = CreateObject("Scripting.FileSystemObject")
Set coquille = CreateObject("WScript.Shell")

dossier = fichiers.GetParentFolderName(WScript.ScriptFullName)
racine = fichiers.GetParentFolderName(fichiers.GetParentFolderName(dossier))

Set raccourci = coquille.CreateShortcut( _
    coquille.SpecialFolders("Desktop") & "\medphyssuivi.lnk")
raccourci.TargetPath = fichiers.GetSpecialFolder(1).Path & "\wscript.exe"
raccourci.Arguments = """" & dossier & "\medphyssuivi.vbs"""
raccourci.WorkingDirectory = racine
raccourci.IconLocation = racine & "\src\medphyssuivi\interface\ressources\logo.ico,0"
raccourci.Description = "MedPhysSuivi : suivi des machines dans le temps"
raccourci.Save

MsgBox "Le raccourci MedPhysSuivi est sur le Bureau.", vbInformation, "MedPhysSuivi"
