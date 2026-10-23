const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('xianyuElectron', {
  isElectron: true,
  isLocalClient: true,
  getMachineId: () => ipcRenderer.invoke('xianyu:activation:get-machine-id'),
  getActivationStatus: () => ipcRenderer.invoke('xianyu:activation:status'),
  getActivationIdentity: () => ipcRenderer.invoke('xianyu:activation:identity'),
  redeemActivationCard: (cardCode) => ipcRenderer.invoke('xianyu:activation:redeem', { cardCode }),
  rebindActivationCard: (cardCode) => ipcRenderer.invoke('xianyu:activation:rebind', { cardCode }),
  notifyMessage: (title, body) => ipcRenderer.invoke('xianyu:notify-message', { title, body }),
})
