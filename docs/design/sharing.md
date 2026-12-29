# Sharing

**Share** in the picture viewer, under a round's winner and under its video, posts a picture or a movie in as few taps as the device allows. The sheet is `static/js/share.js`, the cards are `lib/card.js`, the networks `lib/networks.js`, the drawings beside the steps `lib/howto.js`, and the videos `lib/film.js`, `lib/ending.js` and `lib/mp4.js`. The cards and the videos are from 2026-12-24, the steps from 2026-12-26, and the thin border, the ending and the drawings from 2026-12-28; the code wins over this page.

## For someone who has never done it

People who tried the first version got lost at two points, and in their own words that's what this page is about (2026-12-26):

- *"Something got downloaded somewhere, and I have no idea what to do."* A browser saves a file without a word about it.
- *"I already created a video."* A picture with music plays in the game, so to people it's a video. A big button that said **Make the video** made them think they had missed something. And that they could post to Facebook at all only showed up after they had saved the picture.

So it's written for the least experienced person at the table, and for everybody else it's still quick:

- **The networks are in sight from the start**: a button for each, as a phone's own share sheet shows its apps.
- **What's shared is ready when the sheet opens.** It starts as the picture, which takes a moment. A video gets ready by itself, and nobody is asked to make one: whichever button is clicked first starts it where a browser wants a click, and what was clicked goes on by itself once it's ready.
- **One choice is in sight**: the PicturePlayoff border, or just the picture (or the movie) as it was made. The shape and the words, which few people change, are folded away.
- **Everything says what has happened and what's next**, in whole sentences, at a size people can read, with words rather than symbols on the buttons.

| Where | One tap | Then |
| --- | --- | --- |
| A phone or tablet on the Wi-Fi (`http://192.168…`) | shows the steps for that app | [the steps](#a-phone-step-by-step): save it, open the app, and where to tap in it |
| A phone or tablet where the game is on https | opens the phone's own share sheet | pick the app |
| A computer | saves it and shows the steps for that network | [the steps](#a-computer-step-by-step) |

Google and Apple both ask apps to use the phone's own share sheet, so the game does where a browser lets it. On a computer the usual way is a link to a page that shows the picture, which needs a server with everybody's pictures on it (see [below](#what-the-networks-allow)); without one, it's a file to save and add.

## Everything stays at home

What people share goes from their game to their device, and from there to the app they pick. Nobody else is in between: no server, and not the game's own website either (decided 2026-12-26).

The website could save phones the steps, and that was built and tried the same day. Browsers open a phone's share sheet on secure pages only, and phones join the game over http, so a small page on the game's site took the picture from the game's tab and opened the sheet there. It worked, and it was taken out before anybody had it: a game on people's own computers shouldn't need its maker's website, or hand it a picture of their friends, even if that never leaves the phone. `tests/test_share.py` keeps it that way.

A certificate for the game's own address wouldn't help. Browsers trust none for a home address, so every phone would start with a warning.

## A computer, step by step

A click on a network saves the file and shows four short steps. The first is done before anybody reads it:

1. **Where the file is, and what it's called.** On the computer running the game, **Show me** opens the folder with the file marked in it. On another computer it says where the browser shows its downloads.
2. **One big button opens the site**, beside the steps where there's room for both, so they stay in sight.
3. **What to click there**, in the words on that site's own buttons, in the language people play in, with the button's symbol at its place on a small drawing of the page.
4. **How to pick the file** in the window that opens, with a drawing of where Downloads is in it.

- **It isn't opened at once.** The new window would cover the steps before anybody had read them.
- **The file, not the clipboard.** For a day, a click copied the picture, to paste with Ctrl + V. It's quicker where it works, but people report that Facebook takes a pasted picture in one browser and not in another, no video can be copied, and nobody sees that something was copied. A file works on every site, on every computer, and is what people do with their own photos. **Copy** is still there for those who like it.
- **One file per choice.** The second network doesn't save it again, and another shape gets a name of its own (`… 2`), so the name in the steps is always the right one.
- **Show me** (`folders.py`) never lists the Downloads folder, because macOS asks people for permission before a program may. It looks for the names a browser may have given the file (it adds a number to one that's taken) and shows the newest. Only a page on the computer itself can ask for it.
- **Email or message** is the computer's own share menu, where it has one: Mail, Messages and AirDrop on a Mac.
- The button names come from the sites' help pages, guides from late 2026 and two projects that fill in these forms ([SharkyClips](https://github.com/utkualsir/sharkyclips), [MultiPost](https://github.com/leaperone/MultiPost-Extension)). They change now and then: they're in `lib/networks.js`, one sentence per network. ([How sure each one is](#where-to-tap-in-each-app).)

A browser extension could put the file into the post by itself. One was tried the same day, and set aside: no other app asks people to install something in their browser just to share a picture.

## A phone, step by step

Until 1.6.0 a phone had one button, **Save the picture**, and then general advice: add it in any app. People got stuck at two points (2026-12-28). In the app: they had to open it themselves, and then didn't know which button posts a picture. And with a video on an iPhone or iPad, right after saving it: the steps showed a small arrow pointing down, which looked like downloading it once more, and a share symbol that wasn't on the screen yet. So now people pick the app first, and the steps are for that app:

1. **It gets among the phone's photos**, the only place most of these apps look.
2. **A button opens the app.**
3. **Where to tap in it**: the button's symbol, at its place on a small drawing of the screen.
4. **Pick it.** It's the newest one, so usually the first.

**Another app, or just save it** has the same first step, for everything else.

### Getting it among the photos

- **A picture on an iPhone or iPad:** press and hold it, then **Save to Photos**. That menu's own **Share…** sends only an address (`blob:http://192.168…`, and the same with an `http:` one), useless to anyone else, so the step warns about it.
- **A video on an iPhone or iPad** is a download, and no app reaches Safari's downloads. But Safari's own preview of one can hand it to an app, and that's the shortest way: **Download**, the blue dot, **Downloads**, the video, one tap on it, the share symbol, the app. **Save Video**, in the same place, puts it among the photos, for an app that isn't on offer there.
- **Android:** it's saved at once, and the apps show it among the photos.

What was tried for videos in the simulator (iOS 27.2) and doesn't work from an http page: press and hold on a video (no menu); the movie in an `<img>` (it gets the menu, and **Save to Photos** then silently saves nothing); the movie opened by itself, and **Share** in Safari's menu (its address again).

- **The steps show the screen.** After a download Safari only puts a blue dot, the size of a letter, over the lines beside its address (on an iPad it's a button of its own, right next to Safari's *own* share button, which sends the address). A sentence about that is easy to miss, so there's a drawing of the address bar with a ring around the dot. It's at the same place in all three of Safari's layouts.
- **All of it covers the game's page**, so the steps have to be read before: once the video is saved, the preview and the first step fold up, and the rest fits one screen.
- **The download waits for its own button.** Started at once, Safari's question would cover the steps before anybody had read them.

The iPhone's and the iPad's steps were followed to the letter in the simulator (iOS 27.2), up to the list of apps, and the movie reached Photos with its sound. The button names in the other languages are Apple's own, from its system files.

### Opening the app

The button is a plain link to the network's own address. Each of these networks tells phones to open its app for that: iPhones and iPads with [associated domains](https://developer.apple.com/documentation/xcode/supporting-associated-domains), Android with [app links](https://developer.android.com/training/app-links) (their files read on 2026-12-28, all but Reddit's). It's what Apple and Google ask for, needs no question, and leaves the game's tab as it was; tried in the simulator with Apple News, whose site does the same. Without the app, the network's site opens in a new tab.

An app's own kind of address (fb://, instagram://) was the other way. On a phone without the app, Safari answers *"Safari cannot open the page because the address is invalid"*.

X, Threads, WhatsApp and Telegram open where a post or a message starts, with the text in it. Facebook, Instagram, TikTok and Reddit open on their first screen: they have no address that starts a post with a picture.

### Where to tap in each app

From the companies' help pages, their pictures in the app stores and guides, read on 2026-12-28. Nobody has followed them in the apps yet, so one real post in each is the best check there is.

| App | The button | How sure |
| --- | --- | --- |
| Facebook | a small gray picture symbol, at the right end of "What's on your mind?" | its help and its store pictures. A video becomes a reel, whose last button has other names, so that isn't said |
| Instagram | a plain plus sign, top left (iPad: in the left column), then **POST** | its help and its store pictures; many guides still say "at the bottom" |
| TikTok | a plus sign, bottom center; for a picture **Photo**; then a small square beside the big round button | its help; guides don't agree on which side, so it says "beside" |
| WhatsApp | iPhone: plus sign, bottom left, **Photos**. Android: paper clip, bottom right, **Gallery** | its help. Its new message bar moves the button below the text, so it says "at the bottom" |
| Telegram | paper clip: bottom left on an iPhone, bottom right on Android | its public source code |
| X, Threads | the picture symbol under the text | Threads' help; for X, guides from 2026 |
| Reddit | iPhone: plus sign, top right. Android: at the bottom, or top right soon | its help |

## What the networks allow

Checked in December 2026. **No network takes a picture from a web page's link.** Facebook takes the address of a public page and nothing else, X, Threads, WhatsApp and Telegram take a text, and Reddit a title. Posting for people (the networks' APIs) needs an app each network has approved, and Facebook has none for people's own profiles. So on a computer the picture travels as a file.

Putting each shared picture on a public server would save those steps, and it's what most websites do: the link would show it. It would also mean keeping pictures of people's friends online and answering for them, so the game doesn't.

The logos are the networks' trademarks, drawn by [Simple Icons](https://simpleicons.org) (CC0), and only say which site a button opens. A network more is one entry in `lib/networks.js`.

## What browsers do

What cost time, tried on 2026-12-26 in the iPhone simulator (iOS 27.2) and in Chrome 159:

- **An iPhone gets the picture alone.** With a text beside it, an app that takes only pictures was gone from the share sheet (Preview, here). People also report that [Facebook and WhatsApp](https://developer.apple.com/forums/thread/665812) then post the text instead of the picture, and that Instagram [offers Stories](https://zenn.dev/tgfjt/articles/befba855ee4095) only with an empty title. The text is copied, to paste. Android gets both.
- **Safari opens a window only in the click itself**: after waiting for something else, it blocked it.
- **A window is opened with its address.** Given the address afterwards, Safari showed it in the game's own tab.
- **Browsers copy pictures as PNG only**, and only on secure pages. The PNG is made ahead, so a click takes 0.2 seconds.
- **An iPhone's press-and-hold menu** needs a `blob:` or `http:` picture that can't be selected as text: a `data:` one gets no menu.
- **An iPhone's download** may start long after the tap that asked for it. Its question has a **View** as well, which only plays the video in the tab.
- **The site's window ends where the steps begin**, so they stay in sight. Where that leaves less than 500 pixels, it's a new tab.

## The card

- **The picture is practically as large with the border as without it.** Nobody should have to choose between a large picture and one that says where it's from. The first border made each picture a tall card (4:5, and 9:16 for videos) with the picture's own blurred light above and below it, about 40% of the card. It looked fine on a phone, but a computer shows a tall card narrow, with more blur on its sides, so people saw a much smaller picture and would rather have shared without the border (2026-12-28). Now the card keeps the picture's shape: a hair of a frame, 0.8% of the width, and 5.2% on its lower edge for the words. The picture has 98% of the width.
- **On the lower edge, the topic**, because it's the joke's setup: "Mike turns 40" makes the picture funny to people who weren't there. It can be changed or emptied, since topics are often inside jokes, or name someone. A long one gets two or three smaller lines and an edge up to 8%, and is never cut.
- **Beside it, the logo and PicturePlayoff.com.** The name is the address, so one small line does both jobs. Nothing is ever drawn over the picture.
- **Story**, under **Shape and text**, fills a phone's screen (1080 × 1920) for TikTok, Reels and Stories. The apps leave room above and below a wide picture there, so it costs the picture nothing: the topic goes above it and the line below. No word goes in the top 13% or the bottom 20%, where the apps draw their own.
- Every sheet opens with the normal shape. It used to remember the last one, which would have kept the tall cards for whoever had picked them.

## The ending

A video with the border ends with 3 seconds of ours, as TikTok ends the videos people save from it (asked for on 2026-12-28; the first version had none, so as not to break the loop those apps play videos in). The last picture pulls back into the logo's golden frame, the crown drops on it, and the game's name comes up with its address typed under it. Then it stands for a second, long enough to read.

- It starts from the video's own last picture, so it never cuts away from anything, and it's drawn on the same canvas (`lib/ending.js`), which takes about a third of a second on a Mac.
- No sound was added. Music has rung out by then. A movie's own sound is copied as it is, with silent AAC frames after it, so that picture and sound end together: some apps end a video with its sound.
- For someone who asked for less motion, it fades in, already complete.
- **Just the movie** has no ending, like it has no border.

## With the border, or without

The border (the topic and the line) is picked every time the sheet opens, and the choice isn't remembered: the game is free, and shared pictures are how people hear about it. In return it's asked for openly:

- The other choice is as big and as easy to reach, and nothing is worse without the border. It's the original file, untouched, with whatever the AI company put in it.
- Nothing is worse *with* it either: that's why it's so thin.
- What people see in the preview is all there is. Nothing hidden is added to a file, and no link is tracked. The game itself contacts no network: a button opens its site, as if someone had typed the address.
- The address is in one place, `SITE` in `lib/card.js`, for a fork with a site of its own.

## The text

It's in the poster's voice, not an ad's: the topic, what we did ("We each described a picture, AI painted them, and this one won the vote."), then one line with the address. The address is only the name, *pictureplayoff.com*: mail programs such as Outlook rewrite a whole one (`https://…`) into a long "safelinks" address of their own, which confuses whoever gets the email (2026-12-28). Only Telegram gets the whole one, in a field of its own. The text had three hashtags until 2026-12-26; they read like an ad. Saying that AI painted it also answers what the networks ask. Where only so much fits (280 on X, where Chinese counts double), it leaves out how the game goes, and then the topic.

Two reminders sit under the choices: the real people in the picture (not the AI players in it), whose OK it takes, and the networks' label for AI pictures. TikTok requires that label on realistic ones.

Music made through the game may be posted: ElevenLabs' terms (9 October 2026) allow it on every plan with API access, with no credit needed.

## What can be shared

Pictures of rounds whose results are in, their videos, and what's made in the Lounge. An item of the picture viewer can be shared when it has `share`. The ballot and your own picture before the vote don't, so nobody's picture leaves the game before everyone has voted.

## Videos without video tools

A picture with music is shared as a video of it moving with its music (`lib/moves.js`, as in the viewer), and a winner video gets the border. The browser makes both. A bundled ffmpeg would have added 23 to 68 MB to every install (the `imageio-ffmpeg` package, 0.8.2), a GPL program to an MIT one, and one more unsigned `.exe` for Windows to warn about; the browsers already have hardware encoders.

| Where | Way | It took |
| --- | --- | --- |
| Chrome and Edge on this computer (`localhost`) or over https | fast: WebCodecs, frame by frame | 2 seconds for a 6-second movie, 4 for a 19-second Story (Mac) |
| Safari on an iPhone, iPad or Mac, on any page (iOS 26 on) | fast | 11 seconds for a 19-second Story (iPhone simulator) |
| Chrome and Edge on another device on the Wi-Fi, older iPhones | live: recorded while it plays | as long as the video, and a second or so |
| Firefox | none (no AAC sound): the movie is shared as it is, and the music video isn't offered | |

- **A recording needs a tap first**, because it plays sound. After a tap on **Share** it starts by itself, except on older iPhones, and on a page a QR code has just opened: there it starts with whichever button is tapped first.
- The whole picture shows for 3 seconds before the camera moves (5 in the game): people scroll on sooner than players do. The video ends 0.8 seconds after the music has rung out, not after the file's silence, and [its ending](#the-ending) comes 0.2 seconds after.
- **An encoder has to prove itself first.** The iPhone simulator's Safari says it encodes H.264 High and Main, takes four frames and never answers. So each kind gets eight frames and 1.2 seconds, and one that goes silent halfway is given up on for a recording.
- **Every file is written by `lib/mp4.js`**, also what a browser recorded: Chrome records in fragments, which some apps refuse or show as 0 seconds long.
- **Safari's two mistakes.** It describes its video as full range when it isn't, which would show it washed out, so that is left out of the file. And it wraps the description of its AAC sound in the descriptors around it.
- Waiting for an encoder with a `MessageChannel` starved it on Safari, and nothing ever finished. The code waits for its `dequeue` event.

## Not tried yet

A real iPhone or iPad (the simulator has no hardware encoder, and none of the networks' apps, so nobody has seen **Open Facebook** open Facebook yet), any Android phone, another browser than Safari on an iPhone, the steps in each app and on each network's site with someone signed in, **Show me** on Windows and Linux, Safari on a Mac, Edge on Windows, and videos longer than 30 seconds.
