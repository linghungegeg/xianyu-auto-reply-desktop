/// <reference types="vite/client" />

interface Window {
  xianyuElectron?: {
    isElectron: boolean
    isLocalClient: boolean
    getMachineId?: () => Promise<{ success: boolean; message?: string; data?: { machine_id?: string } | null }>
    getActivationStatus?: () => Promise<{ success: boolean; message?: string; data?: { expire_ts?: number; expired?: boolean; machine_id?: string } | null }>
    getActivationIdentity?: () => Promise<{ success: boolean; message?: string; data?: { card_code?: string; machine_id?: string } | null }>
    redeemActivationCard?: (cardCode: string) => Promise<{ success: boolean; message?: string; data?: { expire_ts?: number; expired?: boolean; machine_id?: string } | null }>
    rebindActivationCard?: (cardCode: string) => Promise<{ success: boolean; message?: string; data?: { expire_ts?: number; expired?: boolean; machine_id?: string } | null }>
    notifyMessage?: (title: string, body: string) => void
  }
}
