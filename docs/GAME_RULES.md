# Game rules

These are the rules as the game engine (`pictureplayoff/game/room.py`) enforces them. The README, the in-game **How to play** sheet and the screens' wording must agree with this page. When this page and the code disagree, the code wins: fix the page.

## Players

- **Roles.** Each player is a person or an AI, and either a **contestant** (creates pictures and votes) or an **observer**, called the commentator on screen. Observers are always AI. They comment on each round and say which picture they'd have picked, but they don't vote.
- **The host** is whoever created the room. Only the host changes options, adds or removes AI players, starts the game and each round, starts or closes voting, crowns the champion and starts a rematch. If the host is offline for 45 seconds, another person can claim host. If the host leaves, the next person becomes host.
- **One game at a time.** A browser that is in a game (from the lobby to the results, without leaving) can't host another one until that game's champion is crowned.
- **Team colors.** Everyone gets a color nobody else in the game wears, drawn at random as they join. A rematch keeps them. People show their initials in it; only AI players have portraits.
- **Leaving.** In the lobby, a player who leaves is removed. Once the game has started, they're marked as left: they stop counting for votes and waits, but stay in the game's history.

### Limits

| What | Limit | Where |
| --- | --- | --- |
| Contestants (people and AI players together) | 3 to 10 | `MIN_CONTESTANTS`, `MAX_CONTESTANTS` |
| Commentators | 0 or 1 (a new one replaces the last) | `MAX_OBSERVERS` |
| Rounds | 1 to 12, 4 by default | `MIN_ROUNDS`, `MAX_ROUNDS`, `DEFAULT_ROUNDS` |
| Writing time limit | off by default; 1 to 999 minutes, 3 by default | `MIN_TIMER_MINUTES`, `MAX_TIMER_MINUTES`, `DEFAULT_TIMER_MINUTES` |
| Name | 30 characters, unique ignoring case | `MAX_NAME_LENGTH` |
| Topic | 120 characters | `MAX_TOPIC_LENGTH` |
| A person's picture description | 800 characters | `MAX_PROMPT_LENGTH` |
| An AI player's (or Lounge character's) description | 1,600 characters | `MAX_AI_PROMPT_LENGTH` |
| Chat message | 600 characters | `MAX_CHAT_LENGTH` |
| AI language | 40 characters | `MAX_LANGUAGE_LENGTH` |
| People in one picture | as many as the image model takes photos | `ImageProvider.max_people` |
| People in an AI player's picture | 1 to 3, drawn by the game | `AI_CAST` |
| Winner video | 13 seconds by default, 15 at most | `DEFAULT_VIDEO_SECONDS`, `MAX_VIDEO_SECONDS` |
| A picture's music | 30 seconds by default, 10 to 60 | `DEFAULT_MUSIC_SECONDS`, `MIN_MUSIC_SECONDS`, `MAX_MUSIC_SECONDS` |

The names in capitals are in `pictureplayoff/config.py`.

## Phases

```
lobby → preparing → ready → topic → drawing → voting → results ─┬─ next round → topic …
                                                                 └─ crown → final → rematch: a new room in the lobby
any phase → closed (the host closes the room, it sits idle, or the server stops)
```

- **Starting** needs at least 3 contestants, an AI key for each feature that's on, and no AI character still being created. The host's **Start the game** says what's in the way.
- **Preparing.** Each AI player takes a copy of its character (personality, art style, voice and what it remembers), then the room is ready and the AI players say hello.

## A round

### The topic

- The topic chooser takes turns among the active contestants in seat order: `contestants[(round - 1) % n]`.
- A person types a topic, or draws one with **Random topic** from the topic decks the host picked, skipping topics this game already played when it can. The host may pick the topic for a person.
- An AI chooser writes its own. It never repeats a topic it picked in any earlier game; after a second repeat it draws one from the decks instead.
- A topic is plain text. Nothing in it changes how the round plays.

### The art style

The lobby's **Art style** setting (room option `gameplay`) decides who picks styles.

- **Everyone picks their own** (`default`). Each person picks a style for their own picture: Photorealistic, any style in the library, or "Your own words" (no style at all). Before each round the host picks how the AI players paint: **Default** (photorealistic), **AI preferred** (each one's favorite style) or **Custom** (one library style for all of them).
- **One style per round** (`style_each_round`). The topic chooser also picks one style for everyone: Photorealistic, a library style or a **Style surprise**. When an AI player picks the topic, the host picks the style before starting the round. Until a style is picked, the round is photorealistic. The host can limit the library styles to some themes (`styleThemes`; none picked means all).
- **Style surprise.** A random library style from the game's themes, preferring ones the game hasn't used yet. Nobody sees it until their own picture is painted; the big screen and players without a picture see it when voting starts. A Style surprise round has no retakes.
- A style is copied into the round when it's picked, so deleting a custom style mid-round can't change it.

### Creating pictures

- People write a description and press **Create picture**. AI players write their own. Pictures are painted in the background.
- **How the AI players paint** (room option `aiPictures`: `humorous`, the default, or `artistic`), one setting for every AI player in the game, shown once the game has one ([AI players](design/ai-players.md)).
  - **Humorous** pictures make the room laugh, each seen through its character's own world, so the picture shows whose it is. With People in pictures on, they make fun of the people in them (who they are comes from their People descriptions) and the situation. Without, they're funny pictures of the topic, and the character stays out of its own picture. Adult humor, nothing explicit, and never about bodies, looks, health, race or religion.
  - **Artistic** pictures lean towards art: a striking image of the topic, still in character.
- **People in pictures** (room option `usePeople`). Every person's picture needs at least one face picked. The game picks one to three people for each AI player's picture. The AI players can be in pictures too, with their portraits; one is in its own picture only when the game picks it for it. The host can limit People to some tags (`peopleTags`). If nobody can be in the pictures when the game starts, the option switches itself off.
- **Retakes.** Each person may retake once per round, until every person has pressed **Create picture** once; then the round locks. A failed retake puts the earlier picture back.
- **The time limit** (`timer`, `timerMinutes`). Every screen counts down. At zero, whatever each person wrote is sent for them; an empty box sends the topic plus "Make it fun and interesting." After that nobody starts or retakes a picture, and a picture that fails is skipped. AI players aren't timed.
- **Failures.** A picture the AI service refuses gets more tries ([pictures](design/pictures.md)). An AI player whose picture fails writes a new scene once, then a simpler one, and is skipped if that fails too.
- What someone is still writing is never shown to anyone else.

### Voting

- Voting starts by itself once every active contestant has a picture (with **Music** on, and its music, waiting a few minutes at most). The host can start it as soon as one picture exists; contestants still working are skipped for that round.
- The ballot is shuffled and numbered, with nothing that tells whose picture is whose. Your own is marked **Yours** and has no **Vote** button.
- Only contestants vote, once each, and never for their own picture. AI contestants vote by looking at the pictures. A custom AI whose text model can't see pictures reads each picture's description instead. The commentator picks a favorite but doesn't vote.
- AI votes and the commentator's pick reach the chat only once the results are in.
- Voting ends when every contestant who can vote has voted, or when the host closes it.

### Results

- Every picture with the most votes wins, and each of their makers gets a round win. A round without votes has no winner.
- Each picture's votes are added to its maker's total.
- With **Winner videos** on, the winning picture (a random one of them in a tie) becomes a short video while the game goes on. Crowning the champion waits for videos still being made, five minutes at most (`VIDEO_WAIT_SECONDS` in `game/room.py`): a slower one still comes to the chat and the Gallery. The next round never waits.

## The crowning

- The host crowns the champion from the results, after the last round or earlier.
- Standings rank by round wins, then by total votes received. Equal records share a place, and the next record takes the next place: 1, 2, 2, 3.
- Everyone in first place is champion. With no round wins at all, there is no champion.
- Then the host's **Back to Home** ends the party for everyone, and **Back to lobby** starts a rematch: a new room with the same people (host first), AI players, colors and options.

## Chat

- People can chat in every phase except the lobby and preparing.
- **How much the AI players talk** is one setting for all of them, the commentator too (room option `chattiness`: `quiet`, `normal`, the default, or `chatty`). It changes how often they speak up by themselves and how long their messages are. A player named in a message, and any person's message, always gets an answer ([the chat](design/chat.md)).
- Anyone in the game can pause the AI players' chat for everyone once the game has started, and anyone can resume it. Crowning the champion resumes it.

## Room options

`rounds`, `timer`, `timerMinutes`, `usePeople`, `peopleTags`, `topicDecks`, `voices`, `videos`, `music`, `aiLanguage`, `gameplay`, `styleThemes`, `aiPictures` and `chattiness`. They lock when the game starts, and a rematch keeps them. A host's next game starts with the options of their last one, as far as they still apply ([lobby and setup](design/lobby-and-setup.md)).

## What players may see

Until the results are in, nothing tells who made which picture: no player ids, descriptions, style names or meaningful file names on the ballot. `pictureplayoff/game/view.py` decides everything a player sees. Drafts reach only their writer. The Gallery and the pictures shown while players wait only include rounds whose results are in. With music on, the ballot gets the round's music all at once.
