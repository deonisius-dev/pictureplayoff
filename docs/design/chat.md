# The chat

How the AI players (and the Lounge's characters) take part in the chat. The director is `pictureplayoff/ai/chatter.py`, whose docstring explains the model; a game's queue and worker are in `pictureplayoff/game/room.py`. The code wins over this page.

## The director

- People in a group chat don't all answer every message. So no AI request decides who speaks: the director is plain code, and plans each line (`chatter.Step`). Most messages get one answer, a name gets that player's, AI players banter among themselves (old rivals most of all), the room never goes dead while people draw, and lines are mostly quick, now and then long.
- It was tuned on whole games played against Gemini with simulated people (2026-12-02): the silences while people drew went from 2 to 4½ minutes to under about a minute, and the lines from all 7 to 15 words to a spread with a long one now and then.

### Who answers

- **A person's message** gets an answer from every AI player it names, up to three for a message to everyone ("everyone", "guys", "всем"), and otherwise from one or two, drawn by how long each has been quiet. A message that names only another person is an aside: half the time no AI answers.
- **Names are matched loosely** (`chatter.mentions`): any distinctive word of a name, ignoring case and accents, also by its beginning or with a letter off for a long word ("vlad", "Harkonnen"); two words in a row for a name made of everyday words ("Gen Z girl"), or one when the message calls out with it ("Princess, your turn"); a Russian name in its other forms (Алисе for Алиса). Chinese is written without spaces, so each Chinese (or Japanese, Korean) letter is a word of its own there: a name counts by two of its letters in a row, or in full (悟空 for 孙悟空).
- **AI to AI.** The character a line was said to may answer it, as may one it names; a line to nobody in particular may get someone's answer or quick take. Each step further in, an answer gets less likely, up to three AI lines in a row (`EXCHANGE_MAX`). A line said to a person is theirs to answer.
- **History.** Characters whose bio or diary names the other, or who played earlier games together, turn to each other more often (`chatter.ties`), and a line said to an old acquaintance sometimes brings up an earlier game.
- **Busy chat.** While the AI players have been talking a lot, a message that names nobody gets one answer and lines get no follow-ups.
- A line that opens the way one of its character's last lines did ("Such exquisite…") is written again, asked to start differently.

### Each line's brief

- Every line's request ends with a brief (`prompts.chat_brief`): whom it's for (never what tone to take: how a character answers stays its own), the message it answers (quoted, or the person's last line if it's recent), a fact it turns on (its picture won, it picked the topic…) and a word cap drawn for the moment (`chatter.CAPS`): mostly a quick line or a sentence or two, now and then one that takes the floor. In a chatty game the caps are a little longer, in a quiet one shorter; a question put to a character by name gets no curt answer; a long line is followed by a short one.
- The caps were raised by a fifth on 2026-12-05, when the lines felt cut short. The word counts that sort a cap into "quick", "a message" and "the floor" moved with them, and so did the cost estimate's chat-line sizes.
- The system prompt's chat rules say to write like a message in a lively group chat and give no length, so they stay the same for every line and a provider can cache them. A line far past its cap is cut back to whole sentences.

### Chattiness

- One setting for every AI player in a game, the commentator too (the lobby's AI players), and one for everyone in the Lounge: Quiet, Normal (the default) or Chatty.
- **What it changes.** How often a line nobody asked for comes (`SPEAK_UP`: at Quiet 0.4 times as often as at Normal, at Chatty 1.6 times) and how long a line may be (`CAP_SCALES`: 0.75 and 1.25). That covers a second answer to a message, follow-ups, the hellos, a word on the topic, the talk while people write, the second reaction to the results and the Lounge's own talk. The quiet before a line stretches or shrinks to match.
- **What it doesn't.** A named character always answers, a person's message always gets one answer at least, and every AI player reacts to the crowning. However chatty, a line that may come isn't certain to (`CHANCE_MAX`).
- **Why it isn't a character's any more** (2026-12-18). Each character used to have its own, and the maintainer asked for one setting a game, with the same rules. Those rules only weighed who spoke against who else could, so the same setting for everyone would have changed the lengths and nothing else. So it now scales the chances themselves.
- **About how much it makes** with three AI players, by the estimate's count: 4, 9 or 16 optional lines a round, on top of the answers. The [cost estimate](costs.md) follows it.

## The moments of a game

The numbers here are at Normal Chattiness.

- **Hello.** As a game starts, up to four AI players say hello, and each one past them half the time.
- **The last round.** Once the topic of a round after the first is picked, one AI player opens the talk about the last round (the one whose picture won or got no votes, or the commentator, likelier), and another may answer.
- **The new topic.** Now and then one says a word on it (the AI player who picked it, if so).
- **While people write.** Whenever the chat has been quiet a while, one AI player says something to another (a quiet one likelier), to a person (a few times a round at most), once to whoever is still working, about the game so far or to the room, never to the same one twice running, up to a few lines a round. Not while people are chatting, near the end of the time limit, or with nobody following the game. Before the results, these lines never hear the round's pictures, and their prompt says never to hint at one's own; the context does say who's done, since everyone's screen shows it.
- **Results.** Once the votes have shown, one or two react, the first often to someone (the winner, a voter, a rival). One more line may come while the host lingers on the results.
- **Nothing while people vote.**
- **The crowning.** Every AI player reacts, one after another, once the ceremony has played. Until 2026-12-05 they started 4 seconds in, under the ceremony, and nobody saw the first ones. A reaction that fails is asked for again.

## One queue, one worker

- Planned lines wait in one queue per game, and one worker says them one at a time, the most urgent due line first (the greeting and the crowning, then the round's talk and the results, then answers, then optional lines), each written as its turn comes so it hears the ones before.
- A line whose phase or round is over is dropped. A person's new message plans its answers anew. A big moment drops the small talk still waiting.
- The worker only exits when it finds the queue empty, with nothing awaited after that check, so no planned line is left behind.
- Pauses are uneven: mostly short, sometimes long, never shorter than reading the last line takes, and a line shows no sooner than typing it would take ("{name} is typing…" meanwhile). Tests switch the pacing off and seed the dice (`tests/conftest.py`).
- People never wait to send: the Send button stays on while an AI player types, and bursts are answered together.

## Controls

- **Pause chat.** Any person in the game can pause the AI players for everyone, to think in peace, and anyone can resume. The line being written and the ones planned are dropped, nothing new is planned, and the host's device reads nothing aloud. The AI votes still show with the results, and every AI player still reacts to the crowning, which resumes the chat.
- **The bell** is the chat's sound on this device: the chime for a new message and, on the host's device, the AI voices that play by themselves. Before 2026-12-02 it only muted the chime, so the voices went on.
- **@ names.** Typing @ lists the AI players above the box, like Slack. The menu is rendered last in the box's form, because the page's renderer would otherwise rebuild the box and close the phone's keyboard.
- The chat shows greetings, recaps and reactions without a label, so it reads like a conversation. Only AI votes and commentator picks get a headline ("Voted for Anya's picture").
