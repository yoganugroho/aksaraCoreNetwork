import Navbar from '@/components/landing/Navbar';
import Hero from '@/components/landing/Hero';
import FeatureGrid from '@/components/landing/FeatureGrid';
import Pipeline from '@/components/landing/Pipeline';
import ForReviewers from '@/components/landing/ForReviewers';
import Roadmap from '@/components/landing/Roadmap';
import Footer from '@/components/landing/Footer';
import DemoLaunchpad from '@/components/demo/DemoLaunchpad';
import { getDemoStatus } from '@/lib/server-api';

export default async function LandingPage() {
  // A public demo instance opens on the role picker instead
  const demo = await getDemoStatus();
  if (demo.enabled) return <DemoLaunchpad demo={demo} />;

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
