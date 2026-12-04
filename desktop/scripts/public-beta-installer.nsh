!macro OptionMeshRequireStopped executable
  ${nsProcess::FindProcess} "${executable}" $R0
  ${If} $R0 != 603 ; No matching process is running.
    ${If} $R0 == 0
      MessageBox MB_OK|MB_ICONEXCLAMATION "Save your work and close OptionMesh. Wait for it to finish shutting down, then try again." /SD IDOK
    ${Else}
      MessageBox MB_OK|MB_ICONEXCLAMATION "Setup could not verify that OptionMesh is closed. Close the terminal, then try again." /SD IDOK
    ${EndIf}
    SetErrorLevel 20
    Quit
  ${EndIf}
!macroend

!macro customCheckAppRunning
  Push $R0
  !insertmacro OptionMeshRequireStopped "${APP_EXECUTABLE_FILENAME}"
  !insertmacro OptionMeshRequireStopped "optionmesh-engine.exe"
  ${nsProcess::Unload}
  Pop $R0
!macroend
