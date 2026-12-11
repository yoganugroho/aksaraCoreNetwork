import AreaMessages from '@/components/i18n/AreaMessages';

export default function JournalAiLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/ai">{children}</AreaMessages>;
}
