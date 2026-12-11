import AreaMessages from '@/components/i18n/AreaMessages';

export default function JournalArticlesLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/articles">{children}</AreaMessages>;
}
