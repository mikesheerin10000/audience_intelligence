import json
import logging

from db.connection import execute_write

logger = logging.getLogger(__name__)

CONFIGS = {
    636: {
        "wikipedia": {"articles": ["Heated Rivalry (novel)", "Heated Rivalry"]},
        "ao3": {"tags": ["Game Changers Series - Rachel Reid", "Heated Rivalry (TV)"], "start_year": 2019},
        "goodreads": {"book_id": "41735449", "title": "Heated Rivalry"},
        "tumblr": {"tags": ["heated rivalry", "heated rivalry book", "game changers rachel reid"], "start_year": 2019},
        "youtube": {"q": "heated rivalry rachel reid", "start_year": 2019},
        "keepa": {"asins": {"B07H5K8SFW": "Heated Rivalry (Kindle, 2019 original)", "B07DCTFR2K": "Game Changer (Kindle, Game Changers #1)", "B09DW1YSGQ": "The Long Game (Kindle, Game Changers #6)"}},
    },
    637: {
        "wikipedia": {"articles": ["Fourth Wing"]},
        "ao3": {"tags": ["The Empyrean - Rebecca Yarros"], "start_year": 2023},
        "goodreads": {"book_id": "61431922", "title": "Fourth Wing"},
        "tumblr": {"tags": ["fourth wing", "fourth wing book", "the empyrean"], "start_year": 2023},
        "youtube": {"q": "fourth wing rebecca yarros", "start_year": 2023},
        "keepa": {"asins": {"B0BGDM197Q": "Fourth Wing (Kindle)"}},
    },
    638: {
        "wikipedia": {"articles": ["A Court of Thorns and Roses"]},
        "ao3": {"tags": ["A Court of Thorns and Roses Series - Sarah J. Maas"], "start_year": 2015},
        "goodreads": {"book_id": "50659467", "title": "A Court of Thorns and Roses"},
        "tumblr": {"tags": ["acotar", "a court of thorns and roses"], "start_year": 2015},
        "youtube": {"q": "acotar court of thorns and roses", "start_year": 2015},
        "keepa": {"asins": {"B00OZP5VRS": "A Court of Thorns and Roses (Kindle)"}},
    },
    639: {
        "wikipedia": {"articles": ["The Last of Us", "The Last of Us (TV series)"]},
        "ao3": {"tags": ["The Last of Us (Video Games)", "The Last of Us (TV)"], "start_year": 2013},
        "tumblr": {"tags": ["the last of us", "tlou"], "start_year": 2013},
        "youtube": {"q": "the last of us", "start_year": 2013},
    },
    640: {
        "wikipedia": {"articles": ["Daisy Jones & The Six", "Daisy Jones & The Six (TV series)"]},
        "ao3": {"tags": ["Daisy Jones & The Six - Taylor Jenkins Reid", "Daisy Jones & The Six (TV)"], "start_year": 2019},
        "goodreads": {"book_id": "40597810", "title": "Daisy Jones & The Six"},
        "tumblr": {"tags": ["daisy jones and the six", "daisy jones"], "start_year": 2019},
        "youtube": {"q": "daisy jones and the six", "start_year": 2018},
        "keepa": {"asins": {"B07DMZ5YR9": "Daisy Jones & The Six (Kindle)"}},
    },
    641: {
        "wikipedia": {"articles": ["The Queen's Gambit (novel)", "The Queen's Gambit (miniseries)"]},
        "ao3": {"tags": ["The Queen's Gambit (TV)", "The Queen's Gambit - Walter Tevis"], "start_year": 2020},
        "goodreads": {"book_id": "62022", "title": "The Queen's Gambit"},
        "tumblr": {"tags": ["the queens gambit", "queens gambit"], "start_year": 2020},
        "youtube": {"q": "queens gambit chess", "start_year": 2016},
        "keepa": {"asins": {"B07H185G5T": "The Queen's Gambit (Kindle)"}},
    },
    642: {
        "wikipedia": {"articles": ["The Witcher", "The Witcher (video game series)", "The Witcher (TV series)"]},
        "ao3": {"tags": ["Wiedźmin | The Witcher - All Media Types"], "start_year": 2015},
        "goodreads": {"book_id": "40603587", "title": "The Last Wish"},
        "tumblr": {"tags": ["the witcher", "witcher"], "start_year": 2015},
        "youtube": {"q": "the witcher", "start_year": 2013},
        "keepa": {"asins": {"B0043M6712": "The Last Wish (Kindle)"}},
    },
    643: {
        "wikipedia": {"articles": ["Salt Fat Acid Heat"]},
        "goodreads": {"book_id": "30753841", "title": "Salt Fat Acid Heat"},
        "tumblr": {"tags": ["salt fat acid heat"], "start_year": 2017},
        "youtube": {"q": "salt fat acid heat samin nosrat", "start_year": 2017},
        "keepa": {"asins": {"B01HMXV0UQ": "Salt Fat Acid Heat (Kindle)"}},
    },
    644: {
        "wikipedia": {"articles": ["Get Organized with The Home Edit"]},
        "goodreads": {"book_id": "40712502", "title": "The Home Edit"},
        "youtube": {"q": "the home edit organizing", "start_year": 2019},
        "keepa": {"asins": {"B07DZLJF1C": "The Home Edit (Kindle)"}},
    },
    645: {
        "wikipedia": {"articles": ["Virgin River (TV series)"]},
        "ao3": {"tags": ["Virgin River (TV)"], "start_year": 2019},
        "goodreads": {"book_id": "184850", "title": "Virgin River"},
        "tumblr": {"tags": ["virgin river"], "start_year": 2019},
        "youtube": {"q": "virgin river robyn carr", "start_year": 2019},
        "keepa": {"asins": {"B009NEIO6Q": "Virgin River (Kindle)"}},
    },
    646: {
        "wikipedia": {"articles": ["It Ends with Us", "It Ends with Us (film)"]},
        "ao3": {"tags": ["It Ends With Us - Colleen Hoover"], "start_year": 2016},
        "goodreads": {"book_id": "27362503", "title": "It Ends With Us"},
        "tumblr": {"tags": ["it ends with us", "colleen hoover"], "start_year": 2016},
        "youtube": {"q": "it ends with us colleen hoover", "start_year": 2016},
        "keepa": {"asins": {"B0176M3U10": "It Ends With Us (Kindle)"}},
    },
    647: {
        "wikipedia": {"articles": ["Bridgerton (novel series)", "Bridgerton"]},
        "ao3": {"tags": ["Bridgerton (TV)", "Bridgerton Series - Julia Quinn"], "start_year": 2020},
        "goodreads": {"book_id": "110391", "title": "The Duke and I"},
        "tumblr": {"tags": ["bridgerton", "bridgerton netflix"], "start_year": 2020},
        "youtube": {"q": "bridgerton julia quinn", "start_year": 2020},
        "keepa": {"asins": {"B00UG8RP8Q": "The Duke and I (Kindle)"}},
    },
}

UPDATE_SQL = """
    UPDATE topic SET source_config = %s::jsonb, updated_at = NOW()
    WHERE id = %s
"""


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    for topic_id, config in CONFIGS.items():
        config_json = json.dumps(config)
        execute_write(UPDATE_SQL, (config_json, topic_id))
        sources = list(config.keys())
        logger.info("Topic %d: wrote %d sources (%s)", topic_id, len(sources), ", ".join(sources))

    print(f"\nDone. Backfilled source_config for {len(CONFIGS)} topics.")


if __name__ == "__main__":
    main()
