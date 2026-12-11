import AreaMessages from '@/components/i18n/AreaMessages';

export default function JournalSpecsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journal-specs">{children}</AreaMessages>;
}
