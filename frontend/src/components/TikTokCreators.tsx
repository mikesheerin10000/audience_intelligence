import type { TikTokCreator } from "../lib/types";

type Props = {
  creators: TikTokCreator[];
};

export default function TikTokCreators({ creators }: Props) {
  if (creators.length === 0) return null;

  return (
    <div className="card table-scroll">
      <h3>Top Creators</h3>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.9rem" }}>
        <thead>
          <tr style={{ borderBottom: "1px solid var(--border, #ddd)", textAlign: "left" }}>
            <th style={{ padding: "0.4rem 0.5rem" }}>Creator</th>
            <th style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>Followers</th>
            <th style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>Posts</th>
            <th style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>Total Views</th>
            <th style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>Videos</th>
          </tr>
        </thead>
        <tbody>
          {creators.map((c) => (
            <tr key={c.username} style={{ borderBottom: "1px solid var(--border, #eee)" }}>
              <td style={{ padding: "0.4rem 0.5rem" }}>
                <a
                  href={`https://www.tiktok.com/@${c.username}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{ fontWeight: 600 }}
                >
                  @{c.username}
                </a>
                {c.nickname && c.nickname !== c.username && (
                  <span className="muted" style={{ marginLeft: "0.4rem", fontSize: "0.85rem" }}>
                    {c.nickname}
                  </span>
                )}
              </td>
              <td style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>
                {c.follower_count.toLocaleString()}
              </td>
              <td style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>
                {c.post_count.toLocaleString()}
              </td>
              <td style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>
                {c.total_views.toLocaleString()}
              </td>
              <td style={{ padding: "0.4rem 0.5rem", textAlign: "right" }}>
                {c.video_count.toLocaleString()}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
