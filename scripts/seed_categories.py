import logging

from db.connection import execute_write

logger = logging.getLogger(__name__)

# Amazon Kindle Store Best Sellers node IDs.
# These are from the zgbs (best sellers) pages, NOT general browse nodes.
# Full list at: https://www.amazon.com/best-sellers-kindle-store/zgbs/digital-text/
# Each node_id maps to a URL like:
#   amazon.com/best-sellers-kindle-store/zgbs/digital-text/{node_id}
# Top-level parent nodes for reference:
#   154606011  Kindle eBooks (root)
#   158566011  Romance
#   157305011  Mystery, Thriller & Suspense
#   156154011  Cookbooks, Food & Wine
#   156699011  Crafts, Hobbies & Home
#   156563011  Self-Help
#   156279011  Humor & Entertainment
#   158597011  Science & Math
#   159818011  Sports & Outdoors
#   157584011  Parenting & Relationships
KINDLE_CATEGORIES = {
    "romance": [
        ("158568011", "Kindle Store > Romance > Contemporary", "Contemporary Romance"),
        ("10886541011", "Kindle Store > Romance > LGBTQ+", "LGBTQ+ Romance"),
        ("6487841011", "Kindle Store > Romance > Romantic Comedy", "Romantic Comedy"),
        ("6487842011", "Kindle Store > Romance > Sports", "Sports Romance"),
        ("6190484011", "Kindle Store > Romance > Paranormal", "Paranormal Romance"),
        ("158571011", "Kindle Store > Romance > Historical", "Historical Romance"),
        ("158574011", "Kindle Store > Romance > Suspense", "Romantic Suspense"),
    ],
    "mystery_thriller": [
        ("6190476011", "Kindle Store > Mystery & Thriller > Cozy", "Cozy Mystery"),
        ("157557011", "Kindle Store > Mystery & Thriller > True Crime", "True Crime"),
        (
            "6190491011",
            "Kindle Store > Mystery & Thriller > Psychological",
            "Psychological Thriller",
        ),
        (
            "11650865011",
            "Kindle Store > Mystery & Thriller > Amateur Sleuth",
            "Amateur Sleuth",
        ),
        (
            "157313011",
            "Kindle Store > Mystery & Thriller > Historical",
            "Historical Mystery",
        ),
    ],
    "food_cooking": [
        ("156260011", "Kindle Store > Cookbooks > Healthy Cooking", "Healthy Cooking"),
        (
            "156207011",
            "Kindle Store > Cookbooks > Regional & International",
            "Regional Cooking",
        ),
        ("156155011", "Kindle Store > Cookbooks > Baking", "Baking"),
        ("156202011", "Kindle Store > Cookbooks > Quick & Easy", "Quick & Easy"),
    ],
    "home_lifestyle": [
        (
            "156886011",
            "Kindle Store > Crafts, Hobbies & Home > How-to & Home Improvement",
            "Home Improvement",
        ),
        (
            "156773011",
            "Kindle Store > Crafts, Hobbies & Home > Home Decorating",
            "Interior Design",
        ),
        (
            "156828011",
            "Kindle Store > Crafts, Hobbies & Home > Gardening & Horticulture",
            "Gardening",
        ),
        (
            "156699011",
            "Kindle Store > Crafts, Hobbies & Home",
            "Crafts, Hobbies & Home",
        ),
    ],
    "self_help_relationships": [
        (
            "156559011",
            "Kindle Store > Relationships > Love & Romance",
            "Love & Romance",
        ),
        (
            "156558011",
            "Kindle Store > Relationships > Interpersonal Relations",
            "Interpersonal Relations",
        ),
        ("156570011", "Kindle Store > Self-Help > Motivational", "Motivational"),
    ],
    "humor_entertainment": [
        ("156281011", "Kindle Store > Humor & Entertainment > Essays", "Humor Essays"),
        ("6361601011", "Kindle Store > Humor & Entertainment > Satire", "Satire"),
    ],
    "science_nature": [
        ("157582011", "Kindle Store > Science > Nature Writing", "Nature Writing"),
        ("159765011", "Kindle Store > Science > Nature & Ecology", "Nature & Ecology"),
    ],
    "sports_outdoors": [
        (
            "159840011",
            "Kindle Store > Sports & Outdoors > Extreme Sports",
            "Extreme Sports",
        ),
        (
            "159860011",
            "Kindle Store > Sports & Outdoors > Martial Arts",
            "Martial Arts",
        ),
        ("157572011", "Kindle Store > Sports & Outdoors > Hiking & Camping", "Hiking"),
    ],
}


def seed_kindle_categories():
    count = 0
    for group_name, categories in KINDLE_CATEGORIES.items():
        for node_id, path, name in categories:
            try:
                execute_write(
                    """
                    INSERT INTO kindle_category (amazon_node_id, category_path, category_name, parent_path)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (amazon_node_id) DO NOTHING
                    """,
                    (node_id, path, name, group_name),
                )
                count += 1
            except Exception as e:
                logger.error("Failed to seed category %s: %s", node_id, e)

    logger.info("Seeded %d Kindle categories", count)
    return count


def seed_initial_topics():
    initial_topics = [
        (
            "cozy-mystery",
            "Cozy Mystery",
            ["cozy mystery", "cozy mysteries", "cozy mystery books", "#cozymystery"],
            "books",
            "mystery",
        ),
        (
            "romance-booktok",
            "Romance BookTok",
            ["romance booktok", "booktok romance", "romancetok"],
            "books",
            "romance",
        ),
        (
            "true-crime",
            "True Crime",
            ["true crime", "true crime podcast", "true crime documentary"],
            "true_crime",
            None,
        ),
        (
            "home-renovation",
            "Home Renovation",
            ["home renovation", "house flipping", "home improvement show"],
            "lifestyle",
            "home",
        ),
        (
            "cooking-competition",
            "Cooking Competition",
            ["cooking competition", "baking challenge", "amateur chef"],
            "food",
            "cooking",
        ),
        (
            "dating-experiment",
            "Dating Experiment",
            ["dating experiment", "dating show", "love experiment"],
            "lifestyle",
            "dating",
        ),
        (
            "survival-challenge",
            "Survival Challenge",
            ["survival challenge", "wilderness challenge", "camping survival"],
            "competition",
            "outdoor",
        ),
        (
            "pet-rescue",
            "Pet Rescue",
            ["pet rescue", "animal rescue", "dog rescue"],
            "lifestyle",
            "pets",
        ),
        (
            "drag-competition",
            "Drag Competition",
            ["drag competition", "drag race", "drag culture"],
            "entertainment",
            "performance",
        ),
        (
            "paranormal-investigation",
            "Paranormal Investigation",
            ["paranormal investigation", "ghost hunting", "haunted places"],
            "entertainment",
            "paranormal",
        ),
    ]

    count = 0
    for slug, display_name, aliases, category, subcategory in initial_topics:
        try:
            execute_write(
                """
                INSERT INTO topic (slug, display_name, aliases, category, subcategory, status)
                VALUES (%s, %s, %s, %s, %s, 'watching')
                ON CONFLICT (slug) DO NOTHING
                """,
                (slug, display_name, aliases, category, subcategory),
            )
            count += 1
        except Exception as e:
            logger.error("Failed to seed topic %s: %s", slug, e)

    logger.info("Seeded %d initial topics", count)
    return count


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    logger.info("Seeding categories and initial topics...")
    seed_kindle_categories()
    seed_initial_topics()
    logger.info("Seeding complete")
