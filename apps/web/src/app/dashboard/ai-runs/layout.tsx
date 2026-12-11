import AreaMessages from '@/components/i18n/AreaMessages';

export default function AiRunsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/ai-runs">{children}</AreaMessages>;
}
