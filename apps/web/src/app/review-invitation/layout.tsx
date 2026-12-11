import AreaMessages from '@/components/i18n/AreaMessages';

export default function ReviewInvitationLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="review-invitation">{children}</AreaMessages>;
}
