import type { Metadata } from 'next';
import Navbar from '@/components/landing/Navbar';
import Hero from '@/components/landing/Hero';
import FeatureGrid from '@/components/landing/FeatureGrid';
import Pipeline from '@/components/landing/Pipeline';
import ForReviewers from '@/components/landing/ForReviewers';
import Roadmap from '@/components/landing/Roadmap';
import Footer from '@/components/landing/Footer';
import DemoLaunchpad from '@/components/demo/DemoLaunchpad';
import PublisherPortal from '@/components/publisher/PublisherPortal';
import { portalMetadata } from '@/components/publisher/metadata';
import { getDemoStatus, getPublisher } from '@/lib/server-api';

export async function generateMetadata(): Promise<Metadata> {
  const [demo, publisher] = await Promise.all([getDemoStatus(), getPublisher()]);
  // The root layout's Aksara title, unless the publisher portal is the home page
  return !demo.enabled && publisher?.home_page === 'PORTAL' ? portalMetadata() : {};
}

export default async function LandingPage() {
  // A public demo instance opens on the role picker instead
  const demo = await getDemoStatus();
  if (demo.enabled) return <DemoLaunchpad demo={demo} />;

  // A super admin can make the publisher portal the home page
  const publisher = await getPublisher();
  if (publisher?.home_page === 'PORTAL') return <PublisherPortal publisher={publisher} />;

  return (
    <div className="min-h-dvh">
      <Navbar />
      <main>
        <Hero />
        <FeatureGrid />
        <Pipeline />
        <ForReviewers />
        <Roadmap />
      </main>
      <Footer />
    </div>
  );
}
