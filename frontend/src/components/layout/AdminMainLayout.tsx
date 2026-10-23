import { useEffect, useState } from 'react'
import { Outlet } from 'react-router-dom'
import { Sidebar } from './Sidebar'
import { TopNavbar } from './TopNavbar'
import { TabsBar } from './TabsBar'
import { Toast } from '@/components/common/Toast'
import { PopupAnnouncementModal } from '@/components/common/PopupAnnouncementModal'
import { getDefaultLoginBrandingSettings, getSystemSettings, LOGIN_BRANDING_UPDATED_EVENT, normalizeLoginBrandingSettings } from '@/api/settings'
import type { LoginBrandingSettings } from '@/types'
import { useUIStore } from '@/store/uiStore'
import { cn } from '@/utils/cn'

export function AdminMainLayout() {
  const { sidebarCollapsed } = useUIStore()
  const [systemName, setSystemName] = useState(getDefaultLoginBrandingSettings()['login.system_name'])

  useEffect(() => {
    let cancelled = false
    let brandingUpdated = false

    const loadSystemName = async () => {
      try {
        const result = await getSystemSettings()
        if (!cancelled && !brandingUpdated && result.success) {
          setSystemName(normalizeLoginBrandingSettings(result.data)['login.system_name'])
        }
      } catch {
        if (!cancelled && !brandingUpdated) {
          setSystemName(getDefaultLoginBrandingSettings()['login.system_name'])
        }
      }
    }

    loadSystemName()

    const handleBrandingUpdated = (event: Event) => {
      const customEvent = event as CustomEvent<LoginBrandingSettings>
      brandingUpdated = true
      setSystemName(customEvent.detail?.['login.system_name'] || getDefaultLoginBrandingSettings()['login.system_name'])
    }

    window.addEventListener(LOGIN_BRANDING_UPDATED_EVENT, handleBrandingUpdated as EventListener)

    return () => {
      cancelled = true
      window.removeEventListener(LOGIN_BRANDING_UPDATED_EVENT, handleBrandingUpdated as EventListener)
    }
  }, [])

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-900 transition-colors duration-200">
      <Sidebar systemName={systemName} />
      <div className={cn(
        'min-h-screen flex flex-col transition-[margin] duration-200',
        'ml-0 sm:ml-16',
        !sidebarCollapsed && 'sm:ml-56'
      )}>
        <div className="sticky top-0 z-40 bg-slate-50 dark:bg-slate-900">
          <TopNavbar systemName={systemName} />
          <TabsBar />
        </div>
        <main className="flex-1 p-3 sm:p-4 lg:p-6 overflow-x-hidden">
          <Outlet />
        </main>
      </div>
      <Toast />
      <PopupAnnouncementModal />
    </div>
  )
}
