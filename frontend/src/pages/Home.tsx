import { Link } from "react-router-dom";

const primarySources = [
  { label: "Kindle", path: "/kindle", description: "Amazon bestseller movements and new releases" },
  { label: "TikTok", path: "/tiktok", description: "Trending topics and viral content signals" },
  { label: "Instagram", path: "/instagram", description: "Emerging creators and hashtag momentum" },
];

const corroborationSources = [
  "Google Trends",
  "Reddit",
  "YouTube",
  "Wikipedia",
  "AO3",
  "Bluesky",
  "Tumblr",
  "Goodreads",
  "OpenLibrary",
  "Keepa BSR",
];

export default function Home() {
  return (
    <div className="page">
      <header className="page-header">
        <div>
          <h1>Audience Intelligence</h1>
          <p className="subtitle">Cross-platform attention radar</p>
        </div>
      </header>

      <section>
        <h2 className="section-title">Primary Discovery Sources</h2>
        <p className="section-desc">
          These sources surface emerging trends and breakout signals. Click one to explore.
        </p>
        <div className="grid grid-3">
          {primarySources.map((s) => (
            <Link key={s.path} to={s.path} className="card-link">
              <div className="card accent">
                <h3 className="home-card-title">{s.label}</h3>
                <p className="home-card-desc">{s.description}</p>
              </div>
            </Link>
          ))}
        </div>
      </section>

      <section>
        <h2 className="section-title">Corroboration Sources</h2>
        <p className="section-desc">
          Once a trend is discovered, these sources provide independent confirmation and depth.
        </p>
        <div className="grid grid-5">
          {corroborationSources.map((name) => (
            <div key={name} className="card inner corroboration-item">{name}</div>
          ))}
        </div>
      </section>
    </div>
  );
}
