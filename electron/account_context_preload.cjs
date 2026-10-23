const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('xianyuAccountContext', {
  getAccountContext: () => ipcRenderer.invoke('xianyu:account-context:get-info'),
})
