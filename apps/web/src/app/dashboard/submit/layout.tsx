import AreaMessages from '@/components/i18n/AreaMessages';

export default function SubmitLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/submit">{children}</AreaMessages>;
}
