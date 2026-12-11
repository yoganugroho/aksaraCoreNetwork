import AreaMessages from '@/components/i18n/AreaMessages';

export default function SubmissionsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/submissions">{children}</AreaMessages>;
}
