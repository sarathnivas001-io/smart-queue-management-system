import React, { useEffect } from 'react';
import { Link } from 'react-router-dom';
import AppIcon from '../components/AppIcon.jsx';
import ThemeSwitcher from '../components/ThemeSwitcher.jsx';

const steps = [
  { number: '01', icon: 'menu', title: 'Browse canteens', text: 'Find a menu that is open for orders.' },
  { number: '02', icon: 'document', title: 'Order ahead', text: 'Choose items and confirm the price at checkout.' },
  { number: '03', icon: 'check', title: 'Track and collect', text: 'Follow your token and pick up when ready.' },
];

const features = [
  { icon: 'building', tone: 'lavender', label: 'Discover', title: 'Browse canteens', text: 'See menus and counter availability.' },
  { icon: 'cart', tone: 'mint', label: 'Order', title: 'Order ahead', text: 'Confirm item prices before checkout.' },
  { icon: 'document', tone: 'blue', label: 'Track', title: 'Follow your token', text: 'See progress from preparation to pickup.' },
  { icon: 'sessions', tone: 'violet', label: 'Prepare', title: 'Keep orders moving', text: 'Staff manage orders in their assigned queues.' },
];

export default function Home() {
  useEffect(() => {
    const sections = document.querySelectorAll('.sqms-home-page .sqms-reveal');
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reducedMotion || !('IntersectionObserver' in window)) {
      sections.forEach((section) => section.classList.add('is-visible'));
      return undefined;
    }

    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible');
          observer.unobserve(entry.target);
        }
      });
    }, { rootMargin: '0px 0px -6% 0px', threshold: 0.12 });
    sections.forEach((section) => observer.observe(section));
    return () => observer.disconnect();
  }, []);

  return (
    <div className="sqms-home-page">
      <div className="sqms-hero-stage">
        <div className="sqms-home-theme-toggle"><ThemeSwitcher /></div>
        <section className="sqms-hero" aria-labelledby="home-title">
          <div className="sqms-hero-inner">
            <div className="sqms-hero-copy">
              <span className="sqms-eyebrow"><span className="sqms-eyebrow-mark" aria-hidden="true" /> Campus dining</span>
              <h1 id="home-title">Order ahead.<br /><span>Skip the queue.</span></h1>
              <p>Discover campus canteens, place orders and track your queue in real time.</p>
              <div className="sqms-hero-actions">
                <Link to="/register" className="sqms-button sqms-button-primary">Get Started</Link>
                <Link to="/login" className="sqms-button sqms-button-secondary">Sign In</Link>
              </div>
              <div className="sqms-hero-note"><AppIcon name="check" size={16} /> Clear prices. Live order updates.</div>
            </div>
          </div>
        </section>
      </div>

      <section id="how-it-works" className="sqms-how-it-works sqms-reveal" aria-labelledby="how-title">
        <div className="sqms-section-heading"><span className="sqms-eyebrow">Three simple steps</span><h2 id="how-title">From menu to pickup.</h2></div>
        <div className="sqms-step-grid">{steps.map((step) => <article className="sqms-step-card" key={step.number}><div className="sqms-step-top"><span className="sqms-step-icon" aria-hidden="true"><AppIcon name={step.icon} size={19} /></span><span>{step.number}</span></div><h3>{step.title}</h3><p>{step.text}</p></article>)}</div>
      </section>

      <section id="features" className="sqms-features sqms-reveal" aria-labelledby="features-title">
        <div className="sqms-section-heading"><span className="sqms-eyebrow">Made for campus dining</span><h2 id="features-title">Everything in one queue.</h2></div>
        <div className="sqms-feature-grid">{features.map((feature) => <article className={"sqms-feature-card tone-" + feature.tone} key={feature.title}><span className="sqms-feature-icon"><AppIcon name={feature.icon} size={19} /></span><span className="sqms-feature-label">{feature.label}</span><h3>{feature.title}</h3><p>{feature.text}</p></article>)}</div>
      </section>
    </div>
  );
}
