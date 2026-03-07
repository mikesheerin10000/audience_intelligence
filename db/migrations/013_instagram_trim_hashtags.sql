-- One-time trim: reduce Instagram hashtag groups from 5 to 3 hashtags each
-- to fit within EnsembleData Wood tier daily unit budget.
-- Only runs once: skips if any group already has <= 3 hashtags.

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM instagram_hashtag_group
        WHERE array_length(hashtags, 1) > 3
        AND name = 'BookStagram'
    ) THEN
        UPDATE instagram_hashtag_group SET hashtags = '{bookstagram,bookrecs,currentlyreading}' WHERE name = 'BookStagram';
        UPDATE instagram_hashtag_group SET hashtags = '{romancebooks,romancereads,romancebookstagram}' WHERE name = 'Romance Books';
        UPDATE instagram_hashtag_group SET hashtags = '{spicybooks,spicyromance,spicybookstagram}' WHERE name = 'Spicy Romance';
        UPDATE instagram_hashtag_group SET hashtags = '{darkromance,darkromancebooks,mafiaromance}' WHERE name = 'Dark Romance';
        UPDATE instagram_hashtag_group SET hashtags = '{romantasy,fantasyromance,fantasybooks}' WHERE name = 'Romantasy';
        UPDATE instagram_hashtag_group SET hashtags = '{womeninperil,romanticthrillers,romanticsuspense}' WHERE name = 'Women in Peril Romance';
        UPDATE instagram_hashtag_group SET hashtags = '{blackromance,blackauthors,blackbookstagram}' WHERE name = 'Black Romance';
        UPDATE instagram_hashtag_group SET hashtags = '{hallmarkromance,sweetromance,hallmarkmovies}' WHERE name = 'Hallmark Romance';
        UPDATE instagram_hashtag_group SET hashtags = '{foodstagram,homecooking,foodie}' WHERE name = 'Food';
        UPDATE instagram_hashtag_group SET hashtags = '{bbq,barbecue,grilling}' WHERE name = 'Barbecue';
        UPDATE instagram_hashtag_group SET hashtags = '{homebaking,baking,bakingfromscratch}' WHERE name = 'Home Baking';
        UPDATE instagram_hashtag_group SET hashtags = '{pastry,pastrychef,bakerylife}' WHERE name = 'Pro Baking';
        UPDATE instagram_hashtag_group SET hashtags = '{homerenovation,homereno,beforeandafter}' WHERE name = 'Home Reno';
        UPDATE instagram_hashtag_group SET hashtags = '{realestate,realtor,dreamhome}' WHERE name = 'Real Estate';
        UPDATE instagram_hashtag_group SET hashtags = '{fixerupper,oldhouselove,homerestoration}' WHERE name = 'Family Reno';
        RAISE NOTICE 'Trimmed Instagram hashtag groups to 3 hashtags each';
    ELSE
        RAISE NOTICE 'Instagram hashtag groups already trimmed, skipping';
    END IF;
END $$;
