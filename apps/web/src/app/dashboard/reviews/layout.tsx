import AreaMessages from '@/components/i18n/AreaMessages';

export default function ReviewsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/reviews">{children}</AreaMessages>;
}
