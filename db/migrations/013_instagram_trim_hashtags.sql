-- One-time trim: reduce Instagram hashtag groups from 5 to 3 hashtags each
-- to fit within EnsembleData Wood tier daily unit budget.
-- Only runs once: skips if all groups already have <= 3 hashtags.

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM instagram_hashtag_group
        WHERE array_length(hashtags, 1) > 3
    ) THEN
        RAISE NOTICE 'All Instagram hashtag groups already have <= 3 hashtags, skipping';
        RETURN;
    END IF;

    UPDATE instagram_hashtag_group SET hashtags = '{bookstagram,bookrecs,currentlyreading}' WHERE name = 'BookStagram' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{romancebooks,romancereads,romancebookstagram}' WHERE name = 'Romance Books' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{spicybooks,spicyromance,spicybookstagram}' WHERE name = 'Spicy Romance' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{darkromance,darkromancebooks,mafiaromance}' WHERE name = 'Dark Romance' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{romantasy,fantasyromance,fantasybooks}' WHERE name = 'Romantasy' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{womeninperil,romanticthrillers,romanticsuspense}' WHERE name = 'Women in Peril Romance' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{blackromance,blackauthors,blackbookstagram}' WHERE name = 'Black Romance' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{hallmarkromance,sweetromance,hallmarkmovies}' WHERE name = 'Hallmark Romance' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{foodstagram,homecooking,foodie}' WHERE name = 'Food' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{bbq,barbecue,grilling}' WHERE name = 'Barbecue' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{homebaking,baking,bakingfromscratch}' WHERE name = 'Home Baking' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{pastry,pastrychef,bakerylife}' WHERE name = 'Pro Baking' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{homerenovation,homereno,beforeandafter}' WHERE name = 'Home Reno' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{realestate,realtor,dreamhome}' WHERE name = 'Real Estate' AND array_length(hashtags, 1) > 3;
    UPDATE instagram_hashtag_group SET hashtags = '{fixerupper,oldhouselove,homerestoration}' WHERE name = 'Family Reno' AND array_length(hashtags, 1) > 3;
    RAISE NOTICE 'Trimmed Instagram hashtag groups to 3 hashtags each';
END $$;
