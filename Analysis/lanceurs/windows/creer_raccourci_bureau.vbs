' Cree sur le Bureau un raccourci vers MedPhysAnalysis, avec son logo.
Option Explicit

Dim fichiers, coquille, dossier, racine, raccourci

Set fichiers = CreateObject("Scripting.FileSystemObject")
Set coquille = CreateObject("WScript.Shell")

dossier = fichiers.GetParentFolderName(WScript.ScriptFullName)
racine = fichiers.GetParentFolderName(fichiers.GetParentFolderName(dossier))

Set raccourci = coquille.CreateShortcut( _
    coquille.SpecialFolders("Desktop") & "\medphysanalysis.lnk")
raccourci.TargetPath = fichiers.GetSpecialFolder(1).Path & "\wscript.exe"
raccourci.Arguments = """" & dossier & "\medphysanalysis.vbs"""
raccourci.WorkingDirectory = racine
raccourci.IconLocation = racine & "\src\medphysanalysis\interface\ressources\logo.ico,0"
raccourci.Description = "MedPhysAnalysis : post-traitement des CQ du cahier de labo"
raccourci.Save

MsgBox "Le raccourci MedPhysAnalysis est sur le Bureau.", vbInformation, "MedPhysAnalysis"
