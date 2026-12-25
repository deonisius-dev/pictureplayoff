"""Versioned schema migrations.

Each entry is applied once, in order, and recorded in SQLite's
``PRAGMA user_version``. Never edit a migration that has shipped; append a
new one instead.
"""

MIGRATION_1 = """
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL UNIQUE,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE people (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    front_image TEXT NOT NULL,
    side_image TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX people_name_unique ON people (name COLLATE NOCASE);

CREATE TABLE characters (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new',
    status_detail TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    background TEXT NOT NULL DEFAULT '',
    portrait_description TEXT NOT NULL DEFAULT '',
    art_style TEXT NOT NULL DEFAULT '',
    portrait_image TEXT,
    voice_prompt TEXT NOT NULL DEFAULT '',
    voice_id TEXT,
    voice_status TEXT NOT NULL DEFAULT 'none',
    voice_error TEXT NOT NULL DEFAULT '',
    voice_sample TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_used_at TEXT
);

CREATE TABLE games (
    id TEXT PRIMARY KEY,
    room_code TEXT NOT NULL,
    status TEXT NOT NULL,
    total_rounds INTEGER NOT NULL,
    options TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX games_updated_idx ON games (updated_at);

CREATE TABLE game_players (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    seat INTEGER NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    role TEXT NOT NULL,
    is_host INTEGER NOT NULL DEFAULT 0,
    color TEXT NOT NULL,
    character_id TEXT,
    person_id TEXT,
    avatar_image TEXT,
    description TEXT NOT NULL DEFAULT '',
    background TEXT NOT NULL DEFAULT '',
    art_style TEXT NOT NULL DEFAULT '',
    score INTEGER NOT NULL DEFAULT 0,
    votes_received INTEGER NOT NULL DEFAULT 0,
    joined_at TEXT NOT NULL,
    left_at TEXT
);
CREATE INDEX game_players_game_idx ON game_players (game_id);

CREATE TABLE rounds (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    number INTEGER NOT NULL,
    chooser_player_id TEXT,
    topic TEXT,
    art_style_mode TEXT NOT NULL DEFAULT 'default',
    art_style_id TEXT,
    art_style_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    winner_player_ids TEXT NOT NULL DEFAULT '[]',
    video_status TEXT,
    video_path TEXT,
    video_error TEXT,
    video_submission_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    UNIQUE (game_id, number)
);

CREATE TABLE submissions (
    id TEXT PRIMARY KEY,
    round_id TEXT NOT NULL REFERENCES rounds (id) ON DELETE CASCADE,
    player_id TEXT NOT NULL,
    prompt TEXT NOT NULL,
    why TEXT NOT NULL DEFAULT '',
    why_audio TEXT,
    people_refs TEXT NOT NULL DEFAULT '[]',
    image_path TEXT NOT NULL,
    sort_key INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (round_id, player_id)
);

CREATE TABLE votes (
    id TEXT PRIMARY KEY,
    round_id TEXT NOT NULL REFERENCES rounds (id) ON DELETE CASCADE,
    voter_player_id TEXT NOT NULL,
    submission_id TEXT NOT NULL,
    feedback TEXT NOT NULL DEFAULT '',
    thought_process TEXT NOT NULL DEFAULT '',
    feedback_audio TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (round_id, voter_player_id)
);

CREATE TABLE observer_comments (
    id TEXT PRIMARY KEY,
    round_id TEXT NOT NULL REFERENCES rounds (id) ON DELETE CASCADE,
    observer_player_id TEXT NOT NULL,
    submission_id TEXT,
    feedback TEXT NOT NULL DEFAULT '',
    feedback_audio TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (round_id, observer_player_id)
);

CREATE TABLE chat_messages (
    id TEXT PRIMARY KEY,
    game_id TEXT NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    player_id TEXT,
    author_name TEXT NOT NULL,
    text TEXT NOT NULL,
    no_response INTEGER NOT NULL DEFAULT 0,
    round_number INTEGER NOT NULL DEFAULT 0,
    phase TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX chat_messages_game_idx ON chat_messages (game_id, created_at);
"""

# Migration 2 (frozen once shipped, like every migration):
# - Topics belong to named decks. Existing topics move into a "Starter deck".
# - Topics are plain text now. The starter topics that used "?" blanks get their text-only wording.
# - People get tags (a JSON list), so a game can use one group of people.
# - Each picture remembers its art style, since players can pick their own.
_TOPIC_REWRITES_2 = (
    ('? on the moon', 'A picnic on the moon'),
    ('? riding a roller coaster', 'Riding a roller coaster'),
    ('? in a spaceship', 'Life aboard a spaceship'),
    ('? in a nightclub', 'A wild night at the club'),
    ('? in medieval times', 'Medieval times'),
    ('? stuck in a video game', 'Stuck inside a video game'),
    ('? first day at school', 'First day at school'),
    ('? running a cat café', 'Running a cat café'),
    ('? at school', 'School days'),
    ('? in a haunted mansion', 'A night in a haunted mansion'),
    ('? in a boxing match', 'The big boxing match'),
    ('? in a hot air balloon', 'Hot air balloon adventure'),
    ('? learning to skateboard', 'Learning to skateboard'),
    ('? as royal king', 'King for a day'),
    ('? ice sculpting contest', 'Ice sculpting contest'),
    ('? lost in desert', 'Lost in the desert'),
    ('? appeared in a fantasy land', 'Waking up in a fantasy land'),
    ('? exploring spooky library', 'Exploring a spooky library'),
    ('? and ? pirate crew', "The world's worst pirate crew"),
    ('? and ? running pizza truck', 'Running a pizza truck'),
    ('? and ? hip-hop dance battle', 'Hip-hop dance battle'),
    ('? and ? running haunted hotel', 'Running a haunted hotel'),
    ('? and ? jungle safari', 'Jungle safari'),
    ('? and ? in zombie apocalypse', 'Surviving the zombie apocalypse'),
    ('? and ? fairy tale castle', 'Fairy tale castle'),
    ('? and ? snowboarding competition', 'Snowboarding competition'),
    ('? and ? at Oktoberfest', 'A day at Oktoberfest'),
    ('? and ? cooking show', 'Cooking show disaster'),
    ('? and ? Paris photo shoot', 'Paris photo shoot'),
    ('? and ? lost in Vegas', 'Lost in Las Vegas'),
    ('? first day at a new job', 'First day at a new job'),
    ('? trying to parallel park', 'Trying to parallel park'),
    ('Big group photo where', 'Big group photo gone wrong'),
    ('? hosting a cooking show', 'Hosting a cooking show'),
    ('? and ? at a rock concert', 'Front row at a rock concert'),
    ('? in zombie apocalypse', 'Zombie apocalypse'),
    ('? lost in supermarket', 'Lost in the supermarket'),
    ('? on reality TV', 'Reality TV star'),
    ('? as fashion influencer', 'Fashion influencer life'),
    ('? at Halloween party', 'Halloween party'),
    ('? at tropical volcano', 'Tropical volcano'),
    ('? as circus clown', 'Circus clown'),
    ('? and ? stuck in traffic jam', 'Stuck in a traffic jam'),
    ('? exploring ancient temple', 'Exploring an ancient temple'),
    ('? and ? as secret agents', 'Secret agents on a mission'),
    ('? and ? at royal wedding', 'The royal wedding'),
    ('? and ? time-travel to 1980s', 'Time travel to the 1980s'),
    ('? and ? as fashion designers', 'Fashion week designers'),
    ('? as a wedding planner', 'Wedding planner chaos'),
    ('? at driving school', 'Driving school'),
    ('? at a cheap motel', 'A night at a cheap motel'),
    ('? at farmers market', 'Farmers market'),
    ('? at kids’ birthday party', 'Kids’ birthday party'),
    ('? as kindergarten storyteller', 'Kindergarten story time'),
    ('? at beach volleyball game', 'Beach volleyball game'),
    ('? working at fast food counter', 'Working the fast food counter'),
    ('? at roller skating rink', 'Roller skating rink'),
    ('? at job interview', 'Job interview'),
    ('? learning to ride bicycle', 'Learning to ride a bicycle'),
    ('? at neighborhood cooking contest', 'Neighborhood cooking contest'),
    ('? at animal shelter adoption day', 'Animal shelter adoption day'),
    ('? practicing selfies with filters', 'Selfies with silly filters'),
    ('? in pottery workshop', 'Pottery workshop'),
    ('? at hair salon makeover', 'Hair salon makeover'),
    ('? lost in giant parking lot', 'Lost in a giant parking lot'),
    ('? on stand-up comedy stage', 'Stand-up comedy night'),
    ('? as taxi driver for whole family', 'Family taxi driver'),
    ('? at city bike-sharing station', 'City bike-sharing station'),
    ('? shopping for shoes', 'Shopping for shoes'),
    ('? in kitchen ingredient disaster', 'Kitchen ingredient disaster'),
    ('? and ? running street food stall', 'Running a street food stall'),
    ('? first time on roller coaster', 'First time on a roller coaster'),
    ('? in hipster coffee shop', 'Hipster coffee shop'),
    ('? at fashion outlet sale', 'Fashion outlet sale'),
    ('? in dance battle with kids', 'Dance battle with kids'),
    ('? as bus tour guide', 'Bus tour guide'),
    ('? starting gardening vlog', 'Starting a gardening vlog'),
    ('? at modern art museum', 'Modern art museum'),
    ('? in photo booth', 'Photo booth'),
    ('? and ? taking picture with statue', 'Posing with a famous statue'),
    ('? and ? at zoo', 'A day at the zoo'),
    ('? and ? decorating tiny apartment', 'Decorating a tiny apartment'),
    ('? and ? taking couple dance lessons', 'Couple dance lessons'),
    ('? in a robot factory', 'Robot factory'),
    ('? decided to start a new life', 'Starting a new life'),
    ('? moved to a different country', 'Moving to a different country'),
    ('? is now a Hollywood star', 'Hollywood star'),
    ('? has to rescue ?', 'Daring rescue mission'),
    ('? is in a Soviet movie', 'Starring in a Soviet movie'),
    ('? is a cult leader', 'Cult leader'),
    ('? is a police officer', 'Police officer on duty'),
    ('? hanging out with famous people', 'Hanging out with famous people'),
    ('? took mysterious medicine', 'Mysterious medicine side effects'),
    ('? is a painter', 'The struggling painter'),
    ('? found a time travel machine', 'Found a time machine'),
    ('? celebrating Christmas', 'Christmas celebration'),
    ('? is now a wrestler', 'Pro wrestling debut'),
)


def _sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


MIGRATION_2 = (
    """
CREATE TABLE topic_decks (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX topic_decks_name_unique ON topic_decks (name COLLATE NOCASE);

INSERT INTO topic_decks (id, name, position, created_at, updated_at)
SELECT 'starter', 'Starter deck', 0, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
WHERE EXISTS (SELECT 1 FROM topics);

CREATE TABLE deck_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deck_id TEXT NOT NULL REFERENCES topic_decks (id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (deck_id, text)
);
INSERT INTO deck_topics (deck_id, text, position, created_at)
SELECT 'starter', text, position, created_at FROM topics ORDER BY position, id;
DROP TABLE topics;
ALTER TABLE deck_topics RENAME TO topics;
CREATE INDEX topics_deck_idx ON topics (deck_id, position);

ALTER TABLE people ADD COLUMN tags TEXT NOT NULL DEFAULT '[]';

ALTER TABLE submissions ADD COLUMN art_style_id TEXT;
ALTER TABLE submissions ADD COLUMN art_style_name TEXT NOT NULL DEFAULT '';
"""
    + "\n".join(
        f"UPDATE OR IGNORE topics SET text = {_sql_text(new)} WHERE text = {_sql_text(old)};"
        for old, new in _TOPIC_REWRITES_2
    )
    + "\nDELETE FROM topics WHERE text IN ("
    + ", ".join(_sql_text(old) for old, _new in _TOPIC_REWRITES_2)
    + ");\n"
)

# Migration 3: chat messages can carry an AI vote, a commentator's pick, a greeting or a reaction to
# the crowning, with a headline ("Voted for Anya's picture") and the picture it is about.
MIGRATION_3 = """
ALTER TABLE chat_messages ADD COLUMN kind TEXT NOT NULL DEFAULT '';
ALTER TABLE chat_messages ADD COLUMN headline TEXT NOT NULL DEFAULT '';
ALTER TABLE chat_messages ADD COLUMN submission_id TEXT;
"""

# Migration 4: AI character portraits use the picture model at 1024x1024, so the separate portrait
# model and size settings are gone. Forget any values saved for them.
MIGRATION_4 = """
DELETE FROM settings WHERE key IN (
    'openai_portrait_model', 'openai_portrait_size', 'google_portrait_model', 'google_portrait_size'
);
"""

# Migration 5: model settings follow the defaults of each new version, unless someone overrides them on
# the Settings page (a saved value). A value saved before that is the same as this version's default
# overrides nothing, so it is forgotten: the setting keeps following the defaults of later versions.
# The values are as the settings table stores them (JSON).
_MODEL_DEFAULTS_5 = (
    ("openai_base_url", '"https://api.openai.com/v1"'),
    ("openai_text_model", '"gpt-6.1-terra"'),
    ("openai_image_model", '"gpt-image-2.6-sunburst"'),
    ("openai_image_size", '"2048x1536"'),
    ("openai_image_quality", '"high"'),
    ("openai_image_complexity", '"high"'),
    ("google_text_model", '"gemini-3.8-flash"'),
    ("google_image_model", '"gemini-3-pro-image"'),
    ("google_image_aspect_ratio", '"4:3"'),
    ("google_image_size", '"2K"'),
    ("google_video_model", '"gemini-omni-1.2-flash"'),
    ("google_video_duration_seconds", "15"),
    ("google_video_resolution", '"720p"'),
    ("google_video_aspect_ratio", '"16:9"'),
    ("elevenlabs_voice_design_model", '"eleven_ttv_v3"'),
    ("elevenlabs_tts_model", '"eleven_flash_v2_5"'),
    ("elevenlabs_output_format", '"mp3_44100_128"'),
)
MIGRATION_5 = "\n".join(
    f"DELETE FROM settings WHERE key = {_sql_text(key)} AND value = {_sql_text(value)};" for key, value in _MODEL_DEFAULTS_5
) + "\n"

# Custom art styles made on the Art page: the person's name and notes, then what AI wrote (the style
# prompt, the description players read and a sample scene) and the example picture it painted.
MIGRATION_6 = """
CREATE TABLE art_styles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL DEFAULT '',
    example_prompt TEXT NOT NULL DEFAULT '',
    example_image TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    status_detail TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX art_styles_name_unique ON art_styles (name COLLATE NOCASE);
"""

# Migration 7: every AI character remembers the topics it picked, so it doesn't pick them again in later
# games. The list outlives the games (deleting one from the gallery keeps its topics); deleting the
# character forgets it. It starts with the topics AI players picked in the games played so far. And the
# OpenAI address is no longer a setting, so a saved one is forgotten.
MIGRATION_7 = """
CREATE TABLE character_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL REFERENCES characters (id) ON DELETE CASCADE,
    topic TEXT NOT NULL,
    game_id TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX character_topics_character_idx ON character_topics (character_id);

INSERT INTO character_topics (character_id, topic, game_id, created_at)
SELECT p.character_id, TRIM(r.topic), r.game_id, r.started_at
FROM rounds r JOIN game_players p ON p.id = r.chooser_player_id
WHERE p.kind = 'ai' AND p.character_id IN (SELECT id FROM characters) AND TRIM(COALESCE(r.topic, '')) != ''
ORDER BY r.started_at, r.number;

DELETE FROM settings WHERE key = 'openai_base_url';
"""

# Migration 8: the Studio, where people paint pictures on their own, outside the games. Each picture keeps
# what it was made with: the description, the art style (its mode, id and name, like a submission) and the
# people's names. ``owner`` is the browser session that made it (the hash of its cookie, as games use),
# so that browser sees the picture as its own and may delete it.
MIGRATION_8 = """
CREATE TABLE studio_pictures (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL DEFAULT '',
    prompt TEXT NOT NULL,
    people_refs TEXT NOT NULL DEFAULT '[]',
    art_style_mode TEXT NOT NULL DEFAULT 'default',
    art_style_id TEXT,
    art_style_name TEXT NOT NULL DEFAULT '',
    image_path TEXT,
    status TEXT NOT NULL DEFAULT 'queued',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX studio_pictures_created_idx ON studio_pictures (created_at);
CREATE INDEX studio_pictures_owner_idx ON studio_pictures (owner, created_at);
"""

# Migration 9: the Starter deck gets 100 more topics. content/topics.txt has them too, so a fresh install's deck
# starts with them; this adds them to a deck made by an earlier version. They go after the topics it has, and one
# it already has (ignoring case) isn't added again. A deck that was renamed is someone's own and stays as it is.
_STARTER_TOPICS_9 = (
    "Assembling flat-pack furniture",
    "Raising a baby dragon",
    "Synchronized swimming team",
    "Building the pyramids",
    "Hot dog eating contest",
    "Gondola ride in Venice",
    "Grandparents' biker gang",
    "Washing skyscraper windows",
    "A new home on Mars",
    "Holi festival of colors",
    "Boy band comeback tour",
    "Shipwrecked on a desert island",
    "Goat yoga class",
    "Elevator stuck between floors",
    "Three wishes from a genie",
    "Fancy hats at the horse races",
    "Sailing with the Vikings",
    "Baking the world's tallest cake",
    "Hot springs with snow monkeys",
    "Toddlers in charge of the office",
    "Royal guard trying not to laugh",
    "Life with a robot butler",
    "Masquerade ball",
    "Magic trick gone wrong",
    "The great donut heist",
    "Bath time for an elephant",
    "Carrying a piano up the stairs",
    "Sunbathing vampires",
    "Epic snowball fight",
    "Wild West saloon",
    "Wine tasting in Tuscany",
    "Chasing the northern lights",
    "Black tie at the bowling alley",
    "Beekeeping for beginners",
    "Commuting by jetpack",
    "Easter egg hunt",
    "Air guitar championship",
    "Searching for Bigfoot",
    "Llama trekking in the Andes",
    "Babysitting triplets",
    "Turned into a frog",
    "Bobsled team tryouts",
    "Sitting for a Renaissance portrait",
    "Ice cream truck on the hottest day",
    "Carnival in Rio",
    "When cats rule the world",
    "Weather report in a hurricane",
    "Zero-gravity dinner party",
    "Lunar New Year parade",
    "TV game show jackpot",
    "Whodunit at a country manor",
    "Jumping into a pile of autumn leaves",
    "Camping in the pouring rain",
    "Tea party with a giant",
    "Skydiving lesson",
    "Chariot race in ancient Rome",
    "Chocolate factory tour",
    "Sleeping in an igloo",
    "Grown-ups in a bouncy castle",
    "Walking ten dogs at once",
    "Meeting your own clone",
    "Thanksgiving family dinner",
    "Cruise ship talent show",
    "Reaching the top of Everest",
    "Prize pumpkin at the county fair",
    "Locked out in pajamas",
    "Mermaid kingdom",
    "Winning Olympic gold",
    "Inventing the wheel in the Stone Age",
    "Lemonade stand empire",
    "Floating market in Bangkok",
    "The day gravity stopped working",
    "Lifeguard on a busy beach",
    "Showing aliens around town",
    "New Year's Eve countdown",
    "Opening night at the opera",
    "Following an old treasure map",
    "Hiding for a surprise party",
    "Brewing a magic potion",
    "Tug-of-war at the company picnic",
    "Samurai training",
    "Tiny portions at a five-star restaurant",
    "Yodeling in the Alps",
    "A house made of candy",
    "Pitching a crazy invention",
    "Muddy music festival",
    "Filming a low-budget monster movie",
    "Racing to catch a flight",
    "Superheroes on their day off",
    "Shark cage diving",
    "Roaring Twenties speakeasy",
    "Beard and mustache contest",
    "Digging up dinosaur bones",
    "Midsummer in Sweden",
    "Karaoke night",
    "Milkshakes at a 1950s diner",
    "A visit from the tooth fairy",
    "Musical chairs showdown",
    "Disco fever in the 1970s",
    "High school reunion",
)
MIGRATION_9 = "\n".join(
    "INSERT INTO topics (deck_id, text, position, created_at) "
    f"SELECT d.id, {_sql_text(topic)}, "
    "(SELECT COALESCE(MAX(t.position) + 1, 0) FROM topics t WHERE t.deck_id = d.id), "
    "strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
    "FROM topic_decks d WHERE d.name = 'Starter deck' "
    f"AND NOT EXISTS (SELECT 1 FROM topics t WHERE t.deck_id = d.id AND t.text = {_sql_text(topic)} COLLATE NOCASE);"
    for topic in _STARTER_TOPICS_9
) + "\n"

# Migration 10: the Starter decks come with the game now, one per language (content/decks), and can't be changed.
# A database's own copy of the (English) Starter deck goes: one nobody changed holds exactly the 202 topics it had
# in version 1.1.0 (below). One that someone changed (a topic added or taken out) is theirs, so it stays with its
# topics as "My Starter deck" (a deck called that already keeps the name, and theirs keeps its old one). A deck
# that was renamed is someone's own and stays as it is.
_STARTER_TOPICS_10 = (
    *(new for _old, new in _TOPIC_REWRITES_2),
    "Restaurant order that went very wrong",
    "First time trying chopsticks",
    "Pet wearing clothes for first time",
    "Painting class with surprising results",
    "Awkward first date",
    *_STARTER_TOPICS_9,
)
_UNCHANGED_STARTER_10 = (
    f"(SELECT COUNT(*) FROM topics t WHERE t.deck_id = topic_decks.id) = {len(_STARTER_TOPICS_10)} "
    "AND NOT EXISTS (SELECT 1 FROM topics t WHERE t.deck_id = topic_decks.id AND t.text NOT IN ("
    + ", ".join(_sql_text(topic) for topic in _STARTER_TOPICS_10)
    + "))"
)
MIGRATION_10 = f"""
UPDATE OR IGNORE topic_decks SET name = 'My Starter deck', updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
WHERE name = 'Starter deck' AND NOT ({_UNCHANGED_STARTER_10});
DELETE FROM topic_decks WHERE name = 'Starter deck' AND {_UNCHANGED_STARTER_10};
DELETE FROM topics WHERE deck_id NOT IN (SELECT id FROM topic_decks);
"""

# Migration 11: AI players' chat messages are read aloud (with AI voices on), and a message keeps its clip, made
# the first time someone plays it. The ElevenLabs audio format isn't a setting any more (every clip is MP3), so a
# value saved for it is forgotten.
MIGRATION_11 = """
ALTER TABLE chat_messages ADD COLUMN audio TEXT;
DELETE FROM settings WHERE key = 'elevenlabs_output_format';
"""

# Migration 12: a character's voice has a profile, worked out by AI with its description: its gender, age, native
# language and accents (JSON), for the audio tags of the lines it reads aloud. NULL until it's worked out, so a
# voice made before keeps sounding as it does, and only its profile is worked out when it next plays.
MIGRATION_12 = """
ALTER TABLE characters ADD COLUMN voice_profile TEXT;
"""

# Migration 13: AI characters remember earlier games. After a game, each AI player writes a diary of it, one per
# character and game (deleting the game or the character forgets it). A character's memory can be reset:
# memory_since is when, and only games finished after it count (NULL: every game). The games played so far get
# their diaries later, when each character next joins a game (memory.MemoryService.catch_up).
MIGRATION_13 = """
CREATE TABLE character_memories (
    character_id TEXT NOT NULL REFERENCES characters (id) ON DELETE CASCADE,
    game_id TEXT NOT NULL REFERENCES games (id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (character_id, game_id)
);

ALTER TABLE characters ADD COLUMN memory_since TEXT;
"""

# Migration 14: a new game starts with the lobby settings its host had in their last game (host_settings, one row
# per host's browser session, JSON), so the Settings page's own default for the rounds is gone. A character can
# have a recording of a voice to clone (a file under media, NULL: its voice is designed from its description).
MIGRATION_14 = """
CREATE TABLE host_settings (
    session_hash TEXT PRIMARY KEY,
    settings TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

ALTER TABLE characters ADD COLUMN voice_recording TEXT;
DELETE FROM settings WHERE key = 'default_rounds';
"""

# Migration 15: with music on (the lobby's Music), every picture gets a soundtrack: its status (composing, ready or
# failed), its file under media, why it couldn't be made, and AI's plan for it (JSON: its title, mood, styles and
# parts). NULL: the picture has no music (its game had music off, or it's from before).
MIGRATION_15 = """
ALTER TABLE submissions ADD COLUMN music_status TEXT;
ALTER TABLE submissions ADD COLUMN music_path TEXT;
ALTER TABLE submissions ADD COLUMN music_error TEXT;
ALTER TABLE submissions ADD COLUMN music_idea TEXT;
"""

# Migration 16: AI plans each winner video before the video model makes it (JSON: where the winning picture sits in
# the clip, the story, and the prompt the video model got, with the images it named). NULL: the round has no video,
# its plan failed (the video was made the old way), or it's from before.
MIGRATION_16 = """
ALTER TABLE rounds ADD COLUMN video_idea TEXT;
"""

# Migration 17: the Lounge (lounge.py) takes the place of the Studio and the chat with characters. Each browser has one
# conversation (``lounges``, by its session's hash), kept until it's ended so a restart doesn't lose it: its options
# (AI voices, music for every picture), the characters there (a copy of each from when it came in, JSON) and its lines.
# An ended conversation stays (ended_at) until every character there has written its diary of it, so a restart in
# between still gets them written.
# Its pictures go where the Studio's went (studio_pictures, so the Studio's pictures stay in the Gallery), now with who
# painted one (an AI character's name and id; '' and NULL: the person), what the person asked a character to paint,
# the character's words about it, the conversation it was made in, and its music (as a game picture's). Once a
# conversation is over, each character that was there writes a diary of it (character_visits), which it remembers
# with its diary of the games.
MIGRATION_17 = """
CREATE TABLE lounges (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    host_name TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    options TEXT NOT NULL DEFAULT '{}',
    guests TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    ended_at TEXT
);
CREATE UNIQUE INDEX lounges_owner_idx ON lounges (owner) WHERE ended_at IS NULL;

CREATE TABLE lounge_lines (
    id TEXT PRIMARY KEY,
    lounge_id TEXT NOT NULL REFERENCES lounges (id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    author_id TEXT NOT NULL,
    author_name TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    speech TEXT NOT NULL DEFAULT '',
    picture_id TEXT,
    audio TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX lounge_lines_order_idx ON lounge_lines (lounge_id, seq);

ALTER TABLE studio_pictures ADD COLUMN lounge_id TEXT;
ALTER TABLE studio_pictures ADD COLUMN painter_name TEXT NOT NULL DEFAULT '';
ALTER TABLE studio_pictures ADD COLUMN character_id TEXT;
ALTER TABLE studio_pictures ADD COLUMN request TEXT NOT NULL DEFAULT '';
ALTER TABLE studio_pictures ADD COLUMN why TEXT NOT NULL DEFAULT '';
ALTER TABLE studio_pictures ADD COLUMN music_status TEXT;
ALTER TABLE studio_pictures ADD COLUMN music_path TEXT;
ALTER TABLE studio_pictures ADD COLUMN music_error TEXT;
ALTER TABLE studio_pictures ADD COLUMN music_idea TEXT;

CREATE TABLE character_visits (
    character_id TEXT NOT NULL REFERENCES characters (id) ON DELETE CASCADE,
    lounge_id TEXT NOT NULL,
    text TEXT NOT NULL,
    happened_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (character_id, lounge_id)
);
"""

# Migration 18: an art style can be created in the Lounge too (lounge.py). It goes into the style library like one made
# on the Art page, and the conversation gets a line about it, as it gets one for each picture: lounge_lines.style_id is
# the custom style (art_styles) the line is about. The characters there react to it once its example is painted.
MIGRATION_18 = """
ALTER TABLE lounge_lines ADD COLUMN style_id TEXT;
"""

# Migration 19: each AI character gets a one-sentence summary of who they are (AI writes it from the profile, in its
# language), shown under the name wherever characters are listed. Empty: not written yet (CharacterService writes the
# missing ones in the background once the server runs).
MIGRATION_19 = """
ALTER TABLE characters ADD COLUMN summary TEXT NOT NULL DEFAULT '';
"""

# Migration 20: each AI character's Chattiness (quiet, normal or chatty), set on its page. The chat's director
# (ai/chatter.py) picks chattier characters more often when nobody is named, and lets their lines run a little longer.
MIGRATION_20 = """
ALTER TABLE characters ADD COLUMN chattiness TEXT NOT NULL DEFAULT 'normal';
"""

# Migration 21: AI characters come with the game, one set per screen language (content/characters). Each goes into
# the library once, as a character like any other: characters.starter is its key ("en:count-dracula"; NULL: one
# people made), and the lists show the ones in the screen's language. starter_characters remembers every one put in
# the library, with a fingerprint of what was put there, so a deleted one never comes back and a newer version
# updates only the ones nobody changed.
MIGRATION_21 = """
ALTER TABLE characters ADD COLUMN starter TEXT;

CREATE TABLE starter_characters (
    key TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    installed_at TEXT NOT NULL
);
"""

# Migration 22: every AI character speaks a language of its own, set from the alphabet its name is written in when it's
# made (alphabets.py: Latin letters English, Cyrillic Russian…). The prompts use it wherever the game or the Lounge
# leaves the AI language to each AI. Empty until the server fills it in for the characters made before
# (CharacterService.fill_languages).
MIGRATION_22 = """
ALTER TABLE characters ADD COLUMN speaks TEXT NOT NULL DEFAULT '';
"""

# Migration 23: what the maker of an AI character wants in its portrait and its voice, in their own words ("older, in a
# top hat"; "deeper and slower, with a French accent"), typed under Edit, More changes. Every new portrait follows
# portrait_notes (the image model gets them with the portrait description), and every new voice voice_notes (AI writes
# the voice's description with them). Empty: none.
MIGRATION_23 = """
ALTER TABLE characters ADD COLUMN portrait_notes TEXT NOT NULL DEFAULT '';
ALTER TABLE characters ADD COLUMN voice_notes TEXT NOT NULL DEFAULT '';
"""

# Migration 24: a picture made in the Lounge can get a short movie, the way a game's winning picture gets its highlight
# video (game/videos.py: AI plans it, the video model makes it). video_status is NULL (none yet), generating, ready or
# failed; video_idea is AI's plan, as rounds.video_idea keeps it; video_made_at is when it was ready, which the
# Gallery's Movies sort by.
MIGRATION_24 = """
ALTER TABLE studio_pictures ADD COLUMN video_status TEXT;
ALTER TABLE studio_pictures ADD COLUMN video_path TEXT;
ALTER TABLE studio_pictures ADD COLUMN video_error TEXT;
ALTER TABLE studio_pictures ADD COLUMN video_idea TEXT;
ALTER TABLE studio_pictures ADD COLUMN video_made_at TEXT;
"""

# Migration 25: a character keeps one voice for each voice service (ElevenLabs, the offline demo, a custom AI).
# characters.voice_id and voice_sample are the voice of voice_service; the other services' voices wait in
# character_voices, so switching services and back finds each voice again, instead of designing a new one and leaving
# the old one in an account (library.sync_voices). Every voice made before this was ElevenLabs', but the demo's
# ("demo-…").
MIGRATION_25 = """
ALTER TABLE characters ADD COLUMN voice_service TEXT;
CREATE TABLE character_voices (
    character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    service TEXT NOT NULL,
    voice_id TEXT NOT NULL,
    voice_sample TEXT,
    saved_at TEXT NOT NULL,
    PRIMARY KEY (character_id, service)
);
UPDATE characters SET voice_service = CASE WHEN voice_id LIKE 'demo-%' THEN 'demo' ELSE 'elevenlabs' END
WHERE voice_id IS NOT NULL AND voice_id != '';
"""

MIGRATIONS: list[str] = [
    MIGRATION_1, MIGRATION_2, MIGRATION_3, MIGRATION_4, MIGRATION_5, MIGRATION_6, MIGRATION_7, MIGRATION_8, MIGRATION_9,
    MIGRATION_10, MIGRATION_11, MIGRATION_12, MIGRATION_13, MIGRATION_14, MIGRATION_15, MIGRATION_16, MIGRATION_17,
    MIGRATION_18, MIGRATION_19, MIGRATION_20, MIGRATION_21, MIGRATION_22, MIGRATION_23, MIGRATION_24, MIGRATION_25,
]
