import AreaMessages from '@/components/i18n/AreaMessages';

export default function IndexingLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/indexing">{children}</AreaMessages>;
}
