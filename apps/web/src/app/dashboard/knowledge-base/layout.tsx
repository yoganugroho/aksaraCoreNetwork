import AreaMessages from '@/components/i18n/AreaMessages';

export default function KnowledgeBaseLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/knowledge-base">{children}</AreaMessages>;
}
