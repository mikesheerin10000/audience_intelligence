import logging

from db.connection import execute_write, execute_query

logger = logging.getLogger(__name__)

KINDLE_CATEGORIES = {
    "romance": [
        ("16577", "Kindle Store > Romance > Contemporary", "Contemporary Romance"),
        ("7588830011", "Kindle Store > Romance > LGBTQ+", "LGBTQ+ Romance"),
        ("6190484011", "Kindle Store > Romance > Romantic Comedy", "Romantic Comedy"),
        ("6487816011", "Kindle Store > Romance > Sports", "Sports Romance"),
        ("10138", "Kindle Store > Romance > Paranormal", "Paranormal Romance"),
        ("158571011", "Kindle Store > Romance > Historical", "Historical Romance"),
        ("158572011", "Kindle Store > Romance > Suspense", "Romantic Suspense"),
    ],
    "mystery_thriller": [
        ("16272", "Kindle Store > Mystery & Thriller > Cozy", "Cozy Mystery"),
        ("16273", "Kindle Store > Mystery & Thriller > True Crime", "True Crime"),
        ("16271", "Kindle Store > Mystery & Thriller > Psychological", "Psychological Thriller"),
        ("7588906011", "Kindle Store > Mystery & Thriller > Amateur Sleuth", "Amateur Sleuth"),
        ("16274", "Kindle Store > Mystery & Thriller > Historical", "Historical Mystery"),
    ],
    "food_cooking": [
        ("156216011", "Kindle Store > Cookbooks > Specific Ingredients", "Specific Ingredients"),
        ("156218011", "Kindle Store > Cookbooks > Regional", "Regional Cooking"),
        ("156209011", "Kindle Store > Cookbooks > Baking", "Baking"),
        ("156230011", "Kindle Store > Cookbooks > Quick & Easy", "Quick & Easy"),
    ],
    "home_lifestyle": [
        ("6211424011", "Kindle Store > Home & Garden > Home Improvement", "Home Improvement"),
        ("6211426011", "Kindle Store > Home & Garden > Interior Design", "Interior Design"),
        ("6211428011", "Kindle Store > Home & Garden > Gardening", "Gardening"),
        ("6211430011", "Kindle Store > Home & Garden > Sustainable Living", "Sustainable Living"),
    ],
    "self_help_relationships": [
        ("10138031", "Kindle Store > Self-Help > Relationships > Dating", "Dating"),
        ("10138032", "Kindle Store > Self-Help > Relationships > Marriage", "Marriage"),
        ("10138033", "Kindle Store > Self-Help > Motivational", "Motivational"),
    ],
    "humor_entertainment": [
        ("4370", "Kindle Store > Humor > Parodies", "Parodies"),
        ("4371", "Kindle Store > Humor > TV & Movie Humor", "TV & Movie Humor"),
    ],
    "science_nature": [
        ("16211", "Kindle Store > Science > Nature Writing", "Nature Writing"),
        ("16212", "Kindle Store > Science > Popular Science", "Popular Science"),
    ],
    "sports_outdoors": [
        ("16251", "Kindle Store > Sports > Extreme Sports", "Extreme Sports"),
        ("16252", "Kindle Store > Sports > Martial Arts", "Martial Arts"),
        ("16253", "Kindle Store > Sports > Hiking", "Hiking"),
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
        ("cozy-mystery", "Cozy Mystery", ["cozy mystery", "cozy mysteries", "cozy mystery books", "#cozymystery"], "books", "mystery"),
        ("romance-booktok", "Romance BookTok", ["romance booktok", "booktok romance", "romancetok"], "books", "romance"),
        ("true-crime", "True Crime", ["true crime", "true crime podcast", "true crime documentary"], "true_crime", None),
        ("home-renovation", "Home Renovation", ["home renovation", "house flipping", "home improvement show"], "lifestyle", "home"),
        ("cooking-competition", "Cooking Competition", ["cooking competition", "baking challenge", "amateur chef"], "food", "cooking"),
        ("dating-experiment", "Dating Experiment", ["dating experiment", "dating show", "love experiment"], "lifestyle", "dating"),
        ("survival-challenge", "Survival Challenge", ["survival challenge", "wilderness challenge", "camping survival"], "competition", "outdoor"),
        ("pet-rescue", "Pet Rescue", ["pet rescue", "animal rescue", "dog rescue"], "lifestyle", "pets"),
        ("drag-competition", "Drag Competition", ["drag competition", "drag race", "drag culture"], "entertainment", "performance"),
        ("paranormal-investigation", "Paranormal Investigation", ["paranormal investigation", "ghost hunting", "haunted places"], "entertainment", "paranormal"),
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
