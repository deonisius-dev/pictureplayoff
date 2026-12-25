# Sharing

**Share** in the picture viewer, under a round's winner and under its video, turns a picture or a movie into something to post: a card in the right shape, the topic, and the text to go with it. The page is `static/js/share.js`, the cards are `lib/card.js`, and the videos are `lib/film.js` and `lib/mp4.js`. Everything below was decided on 2026-12-24; the code wins over this page.

## The card

- **The picture is the point.** It always gets the card's whole width, and nothing is ever drawn over it. What the shape leaves free takes the words, and the room around them is the picture itself, out of focus and dark.
- **Above it, the topic**, because it's the joke's setup: "Mike turns 40" makes the picture funny to people who weren't there. It can be changed or emptied, since topics are often inside jokes, or name someone.
- **Below it, one line**: *Made in the party game* PicturePlayoff.com. The name is the address, so one small line does both jobs. There's no logo over the picture and no end card on videos: they cost the picture attention, and an end card breaks the loop TikTok and Reels play videos in.
- **Three shapes, named by where they go.** *Story* (1080 × 1920) fills a phone's screen, *Post* (1080 × 1350) is the tallest the feeds show whole, and *Chat* keeps the picture's own shape and size, with a slim strip under it. In a Story, no word goes in the top 13% or the bottom 20%, where the apps draw their own. A movie starts as a Story and a picture as a Post; after that, each device starts with the shape it used last.

## With the game's name, or without

The sheet has two choices side by side, each a tap: **Help others find the game** (the topic, the line, and a mention in the text) and **Just the picture**. The first is picked every time the sheet opens, and the choice isn't remembered: the game is free, and shared pictures are how people hear about it. In return it's asked for openly:

- The other choice is as big and as easy to reach, and nothing is worse without the name: same shapes, same quality. In the *Chat* shape it's the original file, untouched, with whatever the AI company put in it.
- What people see in the preview is all there is. Nothing hidden is added to a file, no link is tracked, and the game contacts no social network.
- The address is in one place, `SITE` in `lib/card.js`, for a fork with a site of its own.

## The text

It's in the poster's voice, not an ad's: the topic, what we did ("We each described a picture, AI painted them, and this one won the vote."), then one line with the address and three hashtags (Instagram has been cutting posts to five at most). Saying that AI painted it also answers what the networks ask. Instagram and TikTok ignore text that comes with a shared file, so it's copied to the clipboard as well, and the sheet says so.

Two reminders sit under the choices: the real people in the picture (not the AI players in it), whose OK it takes, and the networks' label for AI pictures. TikTok requires that label on realistic ones.

Music made through the game may be posted: ElevenLabs' terms (9 October 2026) allow it on every plan with API access, with no credit needed.

## What can be shared

Pictures of rounds whose results are in, their videos, and what's made in the Lounge. An item of the picture viewer can be shared when it has `share`. The ballot and your own picture before the vote don't, so nobody's picture leaves the game before everyone has voted.

## Videos without video tools

A picture with music is shared as a video of it moving with its music (`lib/moves.js`, as in the viewer), and a winner video is put on its card. The browser makes both. A bundled ffmpeg would have added 23 to 68 MB to every install (the `imageio-ffmpeg` package, 0.8.2), a GPL program to an MIT one, and one more unsigned `.exe` for Windows to warn about; the browsers already have hardware encoders.

| Where | Way | A 19-second Story took |
| --- | --- | --- |
| Chrome and Edge on this computer (`localhost`) or over https | fast: WebCodecs, frame by frame | 4 seconds (Mac) |
| Safari on an iPhone, iPad or Mac, on any page (iOS 26 on) | fast | 11 seconds (iPhone simulator) |
| Chrome and Edge on another device on the Wi-Fi, older iPhones | live: recorded while it plays | 20 to 23 seconds |
| Firefox | none (no AAC sound): the sheet says so, and shares the picture, or the movie as it is | |

- The whole picture shows for 3 seconds before the camera moves (5 in the game): people scroll on sooner than players do. The video ends 0.8 seconds after the music has rung out, not after the file's silence.
- **An encoder has to prove itself first.** The iPhone simulator's Safari says it encodes H.264 High and Main, takes four frames and never answers. So each kind gets eight frames and 1.2 seconds, and one that goes silent halfway is given up on for a recording.
- **Every file is written by `lib/mp4.js`**, also what a browser recorded: Chrome records in fragments, which some apps refuse or show as 0 seconds long.
- **Safari's two mistakes.** It describes its video as full range when it isn't, which would show it washed out, so that is left out of the file. And it wraps the description of its AAC sound in the descriptors around it.
- Waiting for an encoder with a `MessageChannel` starved it on Safari, and nothing ever finished. The code waits for its `dequeue` event.

## Handing it over

Browsers open the device's share sheet for secure pages only. The computer running the game has one (`localhost`), and so has a game behind https. Phones join over `http://192.168…`, so there the file is saved first and picked in the app. What an iPhone does then, tried in the simulator (iOS 27.2):

- **A picture:** press and hold, then **Save to Photos**. That menu's own **Share…** sends the page's address, useless to anyone else, so the sheet warns about it. The picture has to be a `blob:` or `http:` address that can't be selected as text: a `data:` one gets no menu.
- **A video:** a download asks **View** or **Download**. View only plays it in the tab. Download puts it behind the blue arrow by the address, where the file's share button has the apps and **Save Video**. A download may start long after the tap that asked for it.
- The names of those buttons in each language are Apple's own, from the simulator's system files.

On a computer the sheet links to where each network takes uploads, and a QR code opens the same picture's sheet on a phone.

**Better for phones, once pictureplayoff.com is up:** the game's page can open a page there and hand it the file (`postMessage`), and that page, being secure, opens the phone's real share sheet. Tried between `http://10.0.0.36` and `localhost` in the simulator: a video arrived whole and the share sheet took it. Nothing is uploaded: the file goes from one tab to the other.

## Not tried yet

A real iPhone and Android phone (the simulator has no hardware encoder), posting to the networks themselves, Edge on Windows, and videos longer than 30 seconds.
