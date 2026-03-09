export function bookSearchUrls(
  title: string,
  author?: string | null,
  asin?: string | null,
) {
  const q = encodeURIComponent(`${title}${author ? ` ${author}` : ""} book`);
  return {
    google: `https://www.google.com/search?q=${q}`,
    amazon: asin
      ? `https://www.amazon.com/dp/${asin}`
      : `https://www.amazon.com/s?k=${encodeURIComponent(title)}&i=digital-text`,
    amazonLabel: asin ? `Amazon product page for ${title}` : `Amazon search for ${title}`,
    goodreads: `https://www.goodreads.com/search?q=${encodeURIComponent(title)}`,
  };
}
