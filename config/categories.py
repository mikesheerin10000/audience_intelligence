TREND_CATEGORIES = {
    "books_literature": 22,
    "food_drink": 71,
    "cooking": 122,
    "hobbies_leisure": 64,
    "home_garden": 11,
    "arts_entertainment": 3,
    "tv_shows": 43,
    "reality_tv": 623,
    "games": 8,
    "pets_animals": 66,
    "beauty_fitness": 44,
    "people_society": 14,
    "sports": 20,
    "online_communities": 299,
    "performing_arts": 23,
}

GENRE_SEARCH_QUERIES = [
    "cooking competition 2026", "baking challenge", "home renovation show",
    "true crime documentary", "romance booktok", "cozy mystery",
    "survival challenge", "dating experiment", "fitness transformation",
    "travel vlog series", "family game show", "prank show",
    "music competition", "dance challenge", "fashion makeover",
    "pet rescue", "tiny home build", "garden transformation",
    "street food", "food truck", "amateur chef",
    "drag competition", "wedding planning", "interior design",
    "extreme sports", "martial arts", "esports tournament",
    "paranormal investigation", "mystery solving", "cold case",
    "relationship advice", "couples therapy", "family drama",
    "entrepreneurship", "startup pitch", "small business",
    "outdoor adventure", "camping survival", "wilderness challenge",
    "comedy standup", "improv show", "sketch comedy",
    "historical documentary", "science experiment", "diy craft",
    "reality show audition", "talent show", "singing competition",
    "house flipping", "antique hunting", "storage wars",
    "beauty transformation", "hair makeover", "skincare routine",
    "dog training", "animal rescue", "wildlife documentary",
    "true crime podcast", "unsolved mystery", "forensic investigation",
    "dating show", "love island", "bachelor style",
    "home organization", "decluttering", "minimalism",
    "competitive eating", "food challenge", "restaurant review",
    "ghost hunting", "paranormal activity", "haunted places",
    "car restoration", "mechanic show", "custom builds",
    "tattoo competition", "body modification", "piercing",
    "survivalist", "prepper", "off grid living",
    "chess tournament", "board game", "puzzle competition",
    "cosplay", "comic convention", "anime culture",
    "farm life", "homesteading", "rural living",
    "ice cream making", "chocolate making", "candy shop",
    "wedding dress", "bridal show", "wedding planning reality",
]

BROADER_COMMUNITY_SUBREDDITS = {
    "romance": ["RomanceBooks", "MM_RomanceBooks", "suggestmeabook", "books"],
    "fantasy": ["Fantasy", "books", "suggestmeabook", "ProgressionFantasy"],
    "mystery": ["CozyMystery", "books", "suggestmeabook", "TrueCrime"],
    "scifi": ["scifi", "books", "suggestmeabook", "PrintSF"],
    "ya": ["YAlit", "books", "suggestmeabook", "BookTok"],
    "horror": ["horrorlit", "books", "suggestmeabook", "Horror"],
    "nonfiction": ["nonfiction", "books", "suggestmeabook", "TrueCrime"],
    "tv_drama": ["television", "NetflixBestOf", "StreamingBestOf"],
    "reality_tv": ["television", "reality_tv", "BravoRealHousewives"],
    "cooking": ["cooking", "Baking", "MealPrepSunday", "FoodPorn"],
    "true_crime": ["TrueCrime", "UnresolvedMysteries", "Documentaries"],
    "gaming": ["gaming", "Games", "IndieGaming", "patientgamers"],
}

_BASE_META_SUBREDDITS = [
    "television", "books", "cooking", "HomeImprovement", "TrueCrime",
    "RomanceBooks", "NetflixBestOf", "ObscureMedia", "InternetIsBeautiful",
    "Documentaries", "FoodPorn", "DIY", "gardening", "crafts",
    "boardgames", "yoga", "running", "MealPrepSunday",
    "UnresolvedMysteries", "BeautyGuruChatter",
]

META_SUBREDDITS = sorted(
    {s for s in _BASE_META_SUBREDDITS}
    | {s for subs in BROADER_COMMUNITY_SUBREDDITS.values() for s in subs},
    key=str.lower,
)

TIKTOK_SUBCULTURES = [
    "booktok", "foodtok", "cleantok", "gymtok", "planttok",
    "cottagecore", "dark academia", "cozy gaming",
    "romancetok", "historytok", "trucrimetok", "diytok",
    "beautytok", "fashiontok", "cookingtok", "bakingtok",
    "witchtok", "spiritualtok", "parenttok", "teachertok",
]
