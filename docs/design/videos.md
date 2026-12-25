# Winner videos and movies

With **Winner videos** on, each round's winning picture becomes a short video, made by the AI Settings picks for videos (Google's Gemini Omni by default, or Grok). The Lounge makes movies of pictures the same way. The plan is in `pictureplayoff/game/videos.py` (its docstring has the overview); the code wins over this page.

## AI plans the video

- **The picture is a reference, never a frame.** The original game sent the winning picture as the video's first frame with its description, and the clips stayed where the picture was: people moved a little, then laughed. Now AI looks at the picture and the photos of the people in it, finds what its maker wanted everyone to see, and retells that moment in its world as a short story with shots of its own (`agents.write_video`, `prompts.video_prompt`). It writes the prompt in English, in three timed beats (setup, turn, payoff), with the camera and the sound, no dialogue and no text on screen, and an explicit last action instead of everyone laughing.
- **Why "never a frame".** Until 2026-12-06, AI could also open the clip on the picture or land on it, and mostly did (of 12 saved videos, 7 landed on it and 3 opened on it). Told only "don't open on image 1", Gemini Omni still opened on the picture in 3 videos of 3: AI's first beat staged the picture's own moment and placed people by their spot in it ("bottom left"). So the plan is now told the picture is never a frame, its first shot is a camera setup of its own (another angle, distance or moment), its last isn't the picture's composition either, and people are placed in its own shot (`VIDEO_FRAME_CHOICES`, `VIDEO_FRAME_RULES`). With that, the same three opened on shots of their own and two ended on new shots.
- The plan is kept with the round (`rounds.video_idea`). When it fails, the video is made the original way (`videos.fallback`), the only video that still opens on the picture.

## Nothing names anyone

On 2026-12-02 Gemini Omni refused requests with names that look like real people's ("we can't create videos with real people's names or likenesses"): an AI character with a full name, a description naming James Bond. Every video with one-word names came through. So AI's plan calls each person by what tells them apart in the picture and their photos ("the woman in the red coat"), describes celebrities and famous characters by their look, the list of images names nobody, and `videos.unnamed` takes out any name AI leaves in anyway. Only the fallback sends the description as it was written.

## The people's photos

- Image 1 is the winning picture. The photos of the people in it follow, one each, when the picture shows no more people than the video model keeps apart. A picture with more gets none of their photos, and the picture alone shows them (`fit_people`, `VideoProvider.photos_for`, and the price estimates too). Every video model is told to keep anyone in image 1 exactly as the picture shows them.
- Gemini Omni keeps 2 people apart (`OMNI_MAX_PEOPLE`): a picture of 1 or 2 people sends their photos, one of 3 or more sends the picture alone. It wants images named in plain words ("the first image") and stores nothing (`store: false`). Grok keeps up to 13 apart, wants `<IMAGE_0>` tags, and gets the picture's aspect ratio.

## When it fails

- **Refused.** The next try is planned anew and asked to be safe for work (`prompts.SAFE_VIDEO`, at the end of AI's plan and of the video model's prompt). It also says that anyone who looks like a famous person isn't that person, only someone who happens to look like them: the maintainer asked for that on 2026-12-18, since Omni turns down pictures with someone who looks famous in them. Not tried on Omni yet.
- **The people's photos stay** unless the refusal names real people's likenesses (`REAL_PEOPLE`): the filter may mind what happens in the video, not who is in it. Refused again with their photos, it gets a last try without them, and the picture alone shows everyone (`videos.ask_again`).
  - Until 2026-12-18 the photos went at the first refusal, whatever it was about. After pictures of 3 or more people stopped sending photos (2026-12-10), real games had two winning pictures with 2 people in them: pills going into a soup, and a piano teacher about to slap a pupil's hands with a ruler. Omni refused both the first time, so both videos were made with no photos, though nothing says the photos were the problem.
  - AI's plan for a try without photos still lists who is in the picture. Before, it listed nobody, so AI couldn't match the names in the description to the people in the picture, and `unnamed` had no names to take out.
  - Why a video was refused is kept with its plan (`rounds.video_idea`, `refused`), and the log says whose photos went along.
- Replayed on the 8 winner videos Omni refused in real games in November 2026, today's plan got 5 through; the 3 left were refused even without photos: Omni refuses the picture itself.
- **Anything else.** The video model sometimes fails at random, so a failed video is asked for once more after a short wait. A missing key isn't retried. When the last try fails too, the chat says so in one line, and the results and the Gallery show why.

## In the game

- A video takes minutes, so the results show a card while it's made and the game goes on. The chat says when it's ready, naming whose winning picture it was.
- **The crowning waits for the videos, five minutes at most** (`VIDEO_WAIT_SECONDS`, 2026-12-08). A custom AI's video can take half an hour on one GPU, and the companies' take one to three minutes, so the limit only stops a party waiting on a slow one. Making a video outlives the room since then (a lasting task, as music is): crowning, closing the room or a rematch doesn't cancel it, it lands in the Gallery, and a restart marks one left unfinished as failed (`VIDEO_STOPPED`). Starting the next round never waits.
- Nothing the video model gets says who made the picture.

## The Gallery's Movies

Every winner video from every game (rounds whose results are in) and every Lounge movie, newest first, each with its picture as its poster. A tap plays it in the picture viewer, which steps from one movie to the next. It starts during the tap, so its sound plays.

**Delete movie** in the viewer (and under a game's highlight video) deletes the movie and keeps its picture. It follows the rules for deleting pictures: an admin for a game's, once the game is over, and whoever made a Lounge picture for its movie. The viewer closes then, since the next movie would start playing by itself.

## Picture-in-picture

A video moved to picture-in-picture left a dark box where it played. Its place now shows the picture it was made from, with **Play it here**. The browser's picture-in-picture events don't bubble, so the page listens for them on the way down (and Safari's `webkitpresentationmodechanged`).
