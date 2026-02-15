# Organic Detection Simulation: Fourth Wing

How the pipeline would have detected *Fourth Wing* by Rebecca Yarros as an emerging IP -- without any foreknowledge of the Amazon adaptation announcement.

All numbers below are **real values** from the backfilled `signal_snapshot` and `topic_score` tables for `topic_id=637`.

---

## Background

- **Book published:** May 2, 2023
- **BookTok goes viral:** May-June 2023
- **r/fourthwing created:** June 2023
- **Amazon adaptation announced:** October 2023
- **Dedicated subreddit today:** 190K+ subscribers

The question: **Would the pipeline have flagged Fourth Wing before October 2023?**

---

## Timeline: What the Pipeline Would Have Seen

### June 2023 -- First Signal Appears

The first broader-community mentions appear on June 7, 2023 -- roughly five weeks after the book's release.

| Metric | Value |
|--------|-------|
| `posts_per_day_avg` | 0.29 |
| `comments_per_post_avg` | 28.0 |
| `community_count` | 2 (r/Fantasy + r/suggestmeabook) |

**Pipeline behavior:** A new book is being mentioned across 2 genre communities with high engagement (28 comments per post average). The cross-platform scorer assigns a composite score of **3.5** on June 15 -- low, but the topic is now tracked. A topic resolver matching Google Trends rising queries + Reddit mentions would auto-create "Fourth Wing" as an active topic.

### July-August 2023 -- Organic Growth, Then a Spike

Through July, mentions remain steady at ~0.14 posts/day across 1 community. Then in late August:

| Date | `posts_per_day_avg` | Score | Reddit Velocity |
|------|---------------------|-------|-----------------|
| Aug 17, 2023 | 0.43 | **9.0** | 72.7 |
| Aug 24, 2023 | 0.71 | **12.1** | 97.5 |
| Aug 31, 2023 | 0.29 | **5.7** | 46.5 |

**Pipeline behavior:** The August 24 spike is the **first major velocity event**. Reddit velocity hits 97.5 -- nearly a perfect score. The composite reaches 12.1, the highest Fourth Wing score in 2023 outside of the adaptation announcement period. This 3x jump from the July baseline would trigger a spike alert.

**What caused it:** This aligns with the sustained BookTok wave. The book had been gaining word-of-mouth for 3 months, and the Reddit discussion hit an inflection point in late August as it crossed genre community boundaries.

### September 2023 -- Cooldown

| Date | `posts_per_day_avg` | `community_count` |
|------|---------------------|-------------------|
| Sep 1, 2023 | 0.14 | 1 |

Mentions drop back to baseline. Only 1 community active. Score falls back below 5. This is normal for a first wave -- viral moments crest and retreat.

### October 2023 -- Adaptation Announced

Amazon announces the TV adaptation in mid-October 2023.

| Date | `posts_per_day_avg` | Score | Reddit Velocity |
|------|---------------------|-------|-----------------|
| Oct 19, 2023 | 0.14 | 2.5 | 7.1 |
| Oct 26, 2023 | 0.29 | 3.0 | 8.8 |

**Surprising finding:** The adaptation announcement itself doesn't produce a massive spike in broader-community Reddit mentions. The dedicated r/fourthwing sub (not captured in broader mentions) likely absorbed most of the discussion. This is a limitation of the broader-mentions approach -- it captures organic genre-community interest, but dedicated fanbase reactions may stay within the fanbase sub.

### November 2023 -- Post-Announcement Sustained Activity

| Date | `posts_per_day_avg` | `community_count` | Score | Reddit Velocity |
|------|---------------------|-------------------|-------|-----------------|
| Nov 1, 2023 | 0.43 | 3 | **8.1** | 65.5 |
| Nov 16, 2023 | 0.43 | 3 | **9.6** | 77.4 |

The community count expands to 3 subreddits. The composite score jumps to 8-10 range and sustains for weeks. This is the adaptation announcement producing a **sustained lift** rather than a single spike. Discussion spreads across r/Fantasy, r/books, and r/suggestmeabook simultaneously.

### January 2024 -- Breakout Spike

| Date | Score | Reddit Velocity |
|------|-------|-----------------|
| Jan 4, 2024 | **12.4** | **100.0** |
| Jan 11, 2024 | 9.1 | 74.0 |

The highest composite score of 2023-2024. Reddit velocity hits the maximum of 100. This aligns with the post-holiday reading surge and continued adaptation hype entering the new year.

### 2024 -- Continued Elevated Baseline

Through 2024, the topic maintains periodic velocity spikes:

| Date | Score | Reddit Velocity |
|------|-------|-----------------|
| Oct 24, 2024 | **11.8** | 95.1 |

Mentions bounce between 0.14-0.57 posts/day. Periodic spikes to high scores whenever new adaptation news or sequel information drops.

### Late 2025 -- Major Surge

As adaptation production progresses and *Onyx Storm* (book 3) releases:

| Metric | Nov 2025 | Dec 2025 | Jan 2026 | Feb 2026 |
|--------|----------|----------|----------|----------|
| `posts_per_day_avg` | 0.43 | 0.43 | **15.14** | **16.29** |
| `community_count` | 2 | 1 | 3 | 3 |
| Score (peak) | 8.4 | **12.4** | 6.0 | 4.2 |
| Reddit Velocity (peak) | 67.8 | **100.0** | 48.2 | 34.2 |

December 2025 shows sustained 100.0 velocity for 8 consecutive days (Dec 9-16). Posts per day explode from under 1 to over 15 in January 2026.

---

## Key Findings

### 1. The Pipeline Would Have Flagged Fourth Wing by August 2023

The first velocity spike on **August 24, 2023** (score 12.1, velocity 97.5) would have triggered a dashboard alert. This is **2 months before** the Amazon adaptation was announced in October 2023.

A studio monitoring this pipeline in August 2023 would have seen: a book with growing cross-genre Reddit discussion, high engagement metrics (28+ comments/post), and a velocity spike indicating accelerating interest. This is exactly the signal that identifies IP worth evaluating for adaptation.

### 2. The Topic Was Trackable from June 2023

The first broader-community mentions appear on June 7, 2023. The pipeline would have auto-created Fourth Wing as a tracked topic at this point -- 4 months before the adaptation announcement. Even at this early stage, the 28.0 comments/post average signaled unusual engagement for a brand-new IP.

### 3. The Broader-Mentions Signal Captures Organic Spread

The progression from 2 communities (June) to 3 communities (November) tracks the organic spread of the fandom beyond its dedicated subreddit. Community count is a meaningful signal for IP breakout potential.

### 4. Limitations: Adaptation News Can Be Absorbed by Dedicated Subs

The October 2023 announcement didn't produce a proportional spike in broader mentions (only 0.14-0.29 posts/day). The dedicated r/fourthwing subreddit likely captured most of the reaction. The pipeline's broader-mentions approach is better at detecting organic spread than capturing reactions to specific news events.

### 5. Sustained Elevation Matters More Than Single Spikes

The November 2023 period (score 8-10 sustained across weeks, 3 communities active) is arguably a stronger signal than any single-day spike. It indicates the topic has crossed from viral moment to sustained cultural presence.

---

## Summary

| Milestone | Date | Pipeline Signal |
|-----------|------|-----------------|
| Book publishes | May 2, 2023 | Nothing yet |
| First broader mentions | Jun 7, 2023 | Topic auto-created: 0.29 posts/day, 2 communities, 28 comments/post |
| First velocity spike | Aug 24, 2023 | **Score 12.1, velocity 97.5 -- alert would fire** |
| Adaptation announced | Oct 2023 | Modest lift in broader mentions (absorbed by dedicated sub) |
| Sustained post-announcement activity | Nov 2023 | Score 8-10 sustained, 3 communities, velocity 65-77 |
| Post-holiday breakout | Jan 4, 2024 | **Score 12.4, velocity 100.0 -- breakout alert** |
| Late 2025 surge | Dec 2025 | **8 consecutive days at velocity 100.0** |

**Bottom line:** The pipeline would have identified Fourth Wing as notable IP by August 2023 -- 2 months before the adaptation announcement and 4 months after the topic became trackable. A studio using this tool in mid-2023 would have had a meaningful head start on identifying this opportunity.
