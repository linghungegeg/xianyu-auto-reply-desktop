import type { Account } from '@/types'

export const formatAccountLabel = (account: Pick<Account, 'id' | 'display_name' | 'note' | 'remark'>): string => {
  const nickname = account.display_name?.trim() || account.note?.trim() || account.remark?.trim()
  return nickname ? `${account.id}（${nickname}）` : account.id
}
