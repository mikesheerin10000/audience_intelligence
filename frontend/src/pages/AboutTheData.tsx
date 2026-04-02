import { useState } from "react";
import PageHeader from "../components/PageHeader";

type FaqItem = {
  id: string;
  question: string;
  answer: string;
};

type FaqSection = {
  id: string;
  title: string;
  items: FaqItem[];
};

const sections: FaqSection[] = [
  {
    id: "kindle",
    title: "Kindle / Amazon",
    items: [
      {
        id: "kindle-what",
        question: "What exactly is the Kindle data? Is it sales figures?",
        answer:
          "No. Amazon doesn't publish sales numbers. We track Best Seller Rank (BSR) via Keepa API, which is a relative ranking within categories. A BSR of 500 means it's the 500th best-selling book in that category. Lower is better. BSR updates every few hours and reflects recent sales velocity, not lifetime sales.",
      },
      {
        id: "kindle-ku",
        question: "Is this just Kindle Unlimited, or all digital books?",
        answer:
          "BSR covers all Kindle purchases for that ASIN \u2014 both outright purchases and Kindle Unlimited borrows count toward rank. We track the Kindle edition specifically, not physical. A book can have different BSRs for Kindle vs. paperback vs. hardcover.",
      },
      {
        id: "kindle-physical",
        question: "Does this capture physical book sales?",
        answer:
          "No. Physical editions have separate ASINs and BSRs. We focus on Kindle because digital sales data updates faster and is a better leading indicator of rising interest \u2014 people impulse-buy digitally before ordering physical copies.",
      },
      {
        id: "kindle-niche",
        question: "I only care about niche books. How do you filter out the obvious bestsellers?",
        answer:
          "The spike detector compares a book's current BSR against its own historical average, not against other books. A niche romance going from BSR 50,000 to 5,000 is a much stronger signal than a perennial bestseller hovering at 200. The system surfaces acceleration, not absolute popularity.",
      },
      {
        id: "kindle-promo",
        question: 'What does the "likely promo" flag mean?',
        answer:
          "When a BSR spike coincides with a price drop, we flag it. A book jumping to #500 because Amazon put it on a $1.99 deal is less interesting than one jumping because of organic word-of-mouth. You generally want to focus on organic spikes.",
      },
    ],
  },
  {
    id: "tiktok",
    title: "TikTok",
    items: [
      {
        id: "tiktok-what",
        question: "What TikTok data do we track?",
        answer:
          "We track hashtag volumes (post counts, total views, likes, shares, comments, unique creators) and individual post engagement. We also extract book and IP mentions from post captions using AI. Data comes from EnsembleData's API, not TikTok directly.",
      },
      {
        id: "tiktok-history",
        question: "How far back does TikTok data go?",
        answer:
          "Only 7\u201330 days per API call. We accumulate daily snapshots over time, but we can't backfill years of historical TikTok data. This makes TikTok great for detecting current momentum, not for historical analysis.",
      },
      {
        id: "tiktok-creators",
        question: "Can you tell me which creators are driving a trend?",
        answer:
          "Partially. We track unique creator counts per hashtag and store individual creator profiles (follower counts, post history). But we can't definitively attribute why something is trending to a specific creator without manual investigation.",
      },
    ],
  },
  {
    id: "instagram",
    title: "Instagram",
    items: [
      {
        id: "instagram-what",
        question: "What Instagram data do we have?",
        answer:
          "Hashtag post counts, engagement on recent posts (likes, comments), and unique creator counts. Similar structure to TikTok but with an important limitation below.",
      },
      {
        id: "instagram-less-rich",
        question: "Why is the Instagram data less rich than TikTok?",
        answer:
          "Instagram's API is far more locked down. We can't get hashtag trending or velocity data natively \u2014 we only see total media count (all-time posts with that hashtag) and a sample of recent posts. There's no equivalent of TikTok's \"views per hashtag\" metric. We rely on engagement rate changes on sampled posts as a proxy for momentum.",
      },
    ],
  },
  {
    id: "reddit",
    title: "Reddit & Community Signals",
    items: [
      {
        id: "reddit-what",
        question: "What does Reddit tell us that social media doesn't?",
        answer:
          "Reddit shows depth of engagement \u2014 long-form discussion, fan theories, recommendation threads. A book with an active 10,000-member subreddit where people write paragraphs is a stronger adaptation signal than one with 10M TikTok views of 15-second clips. We track subscriber growth, posting frequency, and comment depth.",
      },
      {
        id: "reddit-history",
        question: "How far back does Reddit data go?",
        answer:
          "The live API only goes back weeks for large subreddits. For historical data, we use Arctic Shift, which has years of archived Reddit data. This lets us see community growth curves over time \u2014 crucial for distinguishing lasting fandoms from flash-in-the-pan trends.",
      },
    ],
  },
  {
    id: "other",
    title: "Other Sources",
    items: [
      {
        id: "wikipedia",
        question: "What does Wikipedia pageview data tell us?",
        answer:
          "Wikipedia tracks general public awareness. A spike in pageviews for a book or author's Wikipedia page often coincides with a news event (adaptation announcement, author interview, award nomination). It's more of a lagging indicator of mainstream crossover than an early discovery signal. Data goes back to July 2015.",
      },
      {
        id: "ao3",
        question: "What is AO3 and why does it matter?",
        answer:
          "Archive of Our Own is the largest fanfiction platform. High fanfic output means the audience is actively creating in the world, not just consuming. This is the strongest signal of an IP with built-in adaptation demand \u2014 these fans will watch, discuss, and evangelize a show. We track monthly new work counts per fandom.",
      },
      {
        id: "goodreads",
        question: "What about Goodreads?",
        answer:
          "We track total ratings, total text reviews, average ratings, and sampled review velocity over time. Goodreads is useful for gauging the size and activity of a book's readership, but the data updates slowly and scrape reliability can vary.",
      },
      {
        id: "trade-press",
        question: "Do you track trade press (Variety, Deadline, THR)?",
        answer:
          "Yes. We monitor RSS feeds for adaptation-related keywords (optioned, greenlit, ordered to series, etc.). This tells you what's already in the pipeline \u2014 useful context, but by definition not early discovery.",
      },
    ],
  },
  {
    id: "ai",
    title: "Role of AI in the Pipeline",
    items: [
      {
        id: "ai-overview",
        question: "Where does AI fit into this?",
        answer:
          "We use two AI systems. Claude handles pattern-matching and discovery tasks \u2014 extracting book mentions from TikTok captions, mapping IPs to the right identifiers on each platform, and generating AI Briefs when a spike is confirmed. Perplexity (via its Sonar API) acts as a web research agent, scanning for early signs of cultural momentum \u2014 viral moments, fan community activity, media coverage, and bestseller buzz. The goal is catching organic audience growth before any adaptation deal is public. Neither AI reads books or makes editorial judgments.",
      },
      {
        id: "ai-communities",
        question: "How does the system find related subreddits, hashtags, and fandoms?",
        answer:
          "Given a book title and author, Claude suggests relevant subreddits, TikTok/Instagram hashtags, AO3 fandom tags, and Wikipedia article names. These suggestions are then validated \u2014 if a suggested subreddit doesn't exist or has no activity, it gets dropped. This works well for IPs with distinctive titles or well-known fandoms, but may miss niche communities that use unexpected naming conventions.",
      },
      {
        id: "ai-book-extraction",
        question: "How are book mentions identified in TikTok captions?",
        answer:
          "TikTok captions are often abbreviated, full of slang, and use emojis in place of words. An LLM parses these captions to extract which book or IP is being discussed. This works reliably for distinctive titles but is less accurate for books with common or generic names.",
      },
      {
        id: "ai-tiktok-book-detection",
        question: "How are books detected from TikTok posts?",
        answer:
          "The TikTok scan pulls captions from scanned TikTok posts to extract specific book titles and authors, then normalizes obvious abbreviations like ACOTAR to the canonical title. It ignores trope-style hashtags unless the caption points to a specific book. When a book spikes in TikTok mentions, it gets cross-platform corroboration checks across Google Trends, Wikipedia, Reddit, Kindle, and web/news signals. Instagram corroboration is currently disabled by default in the automatic path and only run when explicitly requested. This is currently caption-based only: it does not read on-screen text, video frames, or audio, so books mentioned only in the video itself can be missed.",
      },
      {
        id: "ai-generic-titles",
        question: "What happens with generic book titles?",
        answer:
          "A book called \"The Home Edit\" or \"Salt\" will match Reddit posts, TikTok captions, and hashtags that have nothing to do with the book itself. For generic-titled IPs, signal-to-noise is lower and false positives are expected. The system flags matches, but a human review step is needed to filter out coincidental keyword overlap from genuine audience activity.",
      },
      {
        id: "ai-corroboration",
        question: "How does cross-platform corroboration work with AI?",
        answer:
          "When a Kindle BSR spike or TikTok book mention spike is detected, the system checks whether other platforms show concurrent activity for the same IP. Claude helps map the IP to the right identifiers on each platform and the system records match-confidence metadata so weak or ambiguous matches contribute little or nothing. That corroboration is then auto-triaged into high, medium, or noise. High-confidence discoveries are automatically promoted into tracked topics and ongoing monitoring begins; medium-confidence ones stay in review for a human decision.",
      },
      {
        id: "ai-auto-triage",
        question: "What does the agent do automatically after it detects a spike?",
        answer:
          "The autonomous flow is: detect a book-level spike, corroborate it across other sources, score the evidence, assign a triage status, and then decide whether to promote it. High-confidence discoveries are auto-promoted into the tracked portfolio; medium-confidence discoveries stay in the review queue; low-confidence ones remain noise. Promotion is not just a label change \u2014 it creates a tracked topic and starts the background setup needed for ongoing monitoring.",
      },
    ],
  },
  {
    id: "general",
    title: "General",
    items: [
      {
        id: "freshness",
        question: "How fresh is the data?",
        answer:
          "Most sources update daily via scheduled scans. AO3 is monthly. Google Trends has a 1-day lag. Kindle BSR, TikTok, and Reddit are scanned once per day. Instagram scans are currently disabled by default unless explicitly enabled.",
      },
      {
        id: "spike-vs-trend",
        question: 'What\'s the difference between a "spike" and a "trend"?',
        answer:
          "A spike is a sudden short-term jump in a metric (e.g., BSR drops 90% in 2 days). A trend is sustained directional movement over weeks. Spikes get your attention; trends confirm the signal is real. The platform detects both.",
      },
      {
        id: "false-positives",
        question: "How do you avoid false positives?",
        answer:
          "Cross-platform corroboration plus match-quality gating. A BSR spike alone could be a promo, and a TikTok mention spike alone could be a passing trend. The system also downranks or ignores ambiguous matches \u2014 especially for generic titles that collide with ordinary language. Books that still corroborate strongly enough after that filtering are automatically promoted to tracked topics.",
      },
      {
        id: "early-detection",
        question: "How early can we realistically detect something?",
        answer:
          "It depends on the source. Reddit community formation and AO3 fanfic output can signal years before mainstream awareness. TikTok viral moments give days to weeks of lead time. Kindle BSR acceleration typically gives weeks to months. The platform layers these timescales to catch signals at different stages.",
      },
      {
        id: "genres",
        question: "What genres or categories work best?",
        answer:
          "The platform works best for IP with active online fandoms \u2014 romance, fantasy, sci-fi, YA, true crime, food/lifestyle. Literary fiction or older catalog titles with smaller digital footprints generate fewer signals, making them harder to track but potentially higher-value finds when signals do appear.",
      },
    ],
  },
  {
    id: "inbox-watchlist-signals",
    title: "Inbox & Watchlist Signals",
    items: [
      {
        id: "signal-levels",
        question: "What do the signal levels mean (Breakout, Early but rising, etc.)?",
        answer:
          "Signal levels indicate how much a metric changed week-over-week. \"Breakout signal\" means the metric jumped 5x or more vs. the prior week \u2014 a dramatic spike. \"Early but rising\" is 2.5x to under 5x \u2014 notable acceleration. \"Worth watching\" is 2x to under 2.5x \u2014 the minimum threshold to surface in Watchlist / Portfolio. Anything below 2x doesn't appear. These only apply to Portfolio Signals (metrics on your tracked IPs).",
      },
      {
        id: "discovery-signals",
        question: "What about New Discoveries \u2014 how are those scored?",
        answer:
          "New Discoveries come from book-level discovery alerts from Kindle and TikTok, and use a different scale. \"Breakout signal\" means the improvement was 200%+ over baseline. \"Early but rising\" is 50% to under 200%. \"New signal\" means the alert triggered but improvement data isn't available or is below 50%. Separately, the agent assigns each discovery an internal rank based on corroboration quality and triages it as high, medium, or noise. Internal rank is a relative ordering signal, not a probability or a literal measure of adaptation-readiness. When a finding is promoted, it is added to Watchlist / Portfolio and appears in Agent Findings. You can use Seen to clear it from Agent Findings while keeping it tracked, or Unwatch if you are not interested. Actionable discoveries that have not been promoted yet stay in Review Queue.",
      },
      {
        id: "agent-findings-curation",
        question: "Why can Agent Findings counts differ from the raw number of high alerts?",
        answer:
          "Agent Findings in Inbox shows the deduped set of promoted high-rank findings, not every raw high alert. The count can be lower than the raw number of high alerts because repeated sightings of the same book are collapsed into one finding, because some high-rank alerts are still new and therefore remain in Review Queue until they are promoted, and because Seen hides titles you already cleared from your own Inbox until newer promoted evidence arrives.",
      },
      {
        id: "signal-colors",
        question: "What do the card colors mean?",
        answer:
          "Red = Breakout (strongest, needs attention). Yellow = default mid-level signal. Green = mildest (new platform appearance or low-severity alert). The signal level label is also shown as text on each card so the meaning isn't conveyed by color alone.",
      },
      {
        id: "portfolio-vs-discovery",
        question: "What's the difference between Portfolio Signals and New Discoveries?",
        answer:
          "Portfolio Signals are metric changes on IPs you're already tracking \u2014 things like Reddit activity doubling or Wikipedia pageviews spiking. They show absolute values (before \u2192 after) so you can judge significance. New Discoveries are fresh alerts from Kindle and TikTok scans before the system knows whether they deserve ongoing tracking. The agent corroborates and auto-triages them first, then promoted findings appear in Agent Findings while actionable but unpromoted discoveries remain in Review Queue. Seen clears a promoted title from your Inbox without removing it from Watchlist / Portfolio. Lower-confidence ones remain noise.",
      },
      {
        id: "agent-findings-briefs",
        question: "What do AI Brief and Web Intelligence mean on Agent Findings?",
        answer:
          "AI Brief is the agent's synthesized read across the full corroboration set \u2014 Kindle or TikTok spike strength plus whatever other sources confirmed it. Web Intelligence is narrower: it's only the web-research layer looking for media coverage, fan buzz, viral moments, and broader online conversation. So Web Intelligence is one input source; AI Brief is the combined takeaway.",
      },
    ],
  },
  {
    id: "limitations",
    title: "Limitations",
    items: [
      {
        id: "cant-tell",
        question: "What can't this platform tell me?",
        answer:
          "Several important things: whether the story is actually adaptable (rights availability, narrative structure, visual potential); who holds the rights or what deals are in progress; audience demographics beyond platform usage patterns; and whether a competing studio is already pursuing the same IP.",
      },
      {
        id: "international",
        question: "What about international or non-English content?",
        answer:
          "Most of our data sources are English-centric. Reddit, Goodreads, and AO3 skew heavily toward English-language content. TikTok and Instagram have international reach, but our keyword and hashtag tracking is configured for English terms. Non-English IP with crossover potential may show up, but we'll likely detect them later than native-language tools would.",
      },
    ],
  },
];

const SECTION_ORDER = [
  "inbox-watchlist-signals",
  "ai",
  "kindle",
  "tiktok",
  "instagram",
  "reddit",
  "other",
  "general",
  "limitations",
];

function AccordionItem({ item }: { item: FaqItem }) {
  const [open, setOpen] = useState(false);
  const panelId = `faq-panel-${item.id}`;
  const buttonId = `faq-btn-${item.id}`;
  return (
    <div style={{ borderBottom: "1px solid var(--border)" }}>
      <h3 style={{ margin: 0 }}>
        <button
          type="button"
          id={buttonId}
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen((v) => !v)}
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            width: "100%",
            padding: "1rem 0",
            background: "none",
            border: "none",
            cursor: "pointer",
            textAlign: "left",
            color: "var(--ink)",
            fontSize: "0.95rem",
            fontWeight: 600,
            gap: "1rem",
          }}
        >
          <span>{item.question}</span>
          <span
            aria-hidden="true"
            style={{
              flexShrink: 0,
              fontSize: "1.2rem",
              lineHeight: 1,
              color: "var(--ink-muted)",
              transition: "transform 0.2s",
              transform: open ? "rotate(45deg)" : "rotate(0deg)",
            }}
          >
            +
          </span>
        </button>
      </h3>
      {open && (
        <div
          id={panelId}
          role="region"
          aria-labelledby={buttonId}
          style={{
            padding: "0 0 1rem 0",
            color: "var(--ink-muted)",
            fontSize: "0.9rem",
            lineHeight: 1.6,
          }}
        >
          {item.answer}
        </div>
      )}
    </div>
  );
}

export default function AboutTheData() {
  const orderedSections = [...sections].sort(
    (left, right) => SECTION_ORDER.indexOf(left.id) - SECTION_ORDER.indexOf(right.id),
  );

  return (
    <div className="page">
      <PageHeader
        title="About the Data"
        subtitle="How to read Inbox, Watchlist / Portfolio, and the source signals underneath them"
      />

      <div style={{ maxWidth: 760 }}>
        {orderedSections.map((section) => (
          <section key={section.id} id={section.id} style={{ marginBottom: "2rem", scrollMarginTop: "1rem" }}>
            <h2
              className="section-title"
              style={{ marginBottom: "0.25rem" }}
            >
              {section.title}
            </h2>
            <div>
              {section.items.map((item) => (
                <AccordionItem key={item.id} item={item} />
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}
