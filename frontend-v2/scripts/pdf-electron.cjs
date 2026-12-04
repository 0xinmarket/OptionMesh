// Build-only, isolated renderer: no terminal, activation, backend or user profile.
const { app, BrowserWindow, session } = require('electron')
app.enableSandbox()
app.setPath('userData', process.env.OPTIONMESH_PDF_PROFILE)
app.whenReady().then(() => {
  session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false))
  const window = new BrowserWindow({ show: false, width: 1240, height: 1754,
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false } })
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.loadURL('about:blank')
})
app.on('window-all-closed', () => app.quit())
