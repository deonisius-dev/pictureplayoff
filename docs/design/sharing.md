# Sharing

**Share** in the picture viewer, under a round's winner and under its video, posts a picture or a movie in as few taps as the device allows. The sheet is `static/js/share.js`, the cards are `lib/card.js`, the networks `lib/networks.js`, and the videos `lib/film.js` and `lib/mp4.js`. The cards and the videos are from 2026-12-24, the one button from 2026-12-26; the code wins over this page.

## For someone who has never done it

People who tried the first version got lost at two points, and in their own words that's what this page is about (2026-12-26):

- *"Something got downloaded somewhere, and I have no idea what to do."* A browser saves a file without a word about it.
- *"I already created a video."* A picture with music plays in the game, so to people it's a video. A big button that said **Make the video** made them think they had missed something. And that they could post to Facebook at all only showed up after they had saved the picture.

So it's written for the least experienced person at the table, and for everybody else it's still quick:

- **The networks are in sight from the start**: a button for each on a computer, and Facebook and WhatsApp by name on a phone's one button.
- **What's shared is ready when the sheet opens.** It starts as the picture, which takes a moment. A video gets ready by itself, and nobody is asked to make one: whichever button is clicked first starts it where a browser wants a click, and what was clicked goes on by itself once it's ready.
- **One choice is in sight**: the PicturePlayoff border, or just the picture (or the movie) as it was made. The shape and the words, which few people change, are folded away.
- **Everything says what has happened and what's next**, in whole sentences, at a size people can read, with words rather than symbols on the buttons.

| Where | One tap | Then |
| --- | --- | --- |
| A phone or tablet on the Wi-Fi (`http://192.168…`) | saves it | [its own steps](#a-phone-step-by-step), and it's posted like any photo |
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
3. **What to click there**, in the words on that site's own buttons, in the language people play in.
4. **How to pick the file** in the window that opens.

- **It isn't opened at once.** The new window would cover the steps before anybody had read them.
- **The file, not the clipboard.** For a day, a click copied the picture, to paste with Ctrl + V. It's quicker where it works, but people report that Facebook takes a pasted picture in one browser and not in another, no video can be copied, and nobody sees that something was copied. A file works on every site, on every computer, and is what people do with their own photos. **Copy** is still there for those who like it.
- **One file per choice.** The second network doesn't save it again, and another shape gets a name of its own (`… 2`), so the name in the steps is always the right one.
- **Show me** (`folders.py`) never lists the Downloads folder, because macOS asks people for permission before a program may. It looks for the names a browser may have given the file (it adds a number to one that's taken) and shows the newest. Only a page on the computer itself can ask for it.
- **Email or message** is the computer's own share menu, where it has one: Mail, Messages and AirDrop on a Mac.
- The button names come from the sites' help pages, guides from late 2026 and two projects that fill in these forms ([SharkyClips](https://github.com/utkualsir/sharkyclips), [MultiPost](https://github.com/leaperone/MultiPost-Extension)). They change now and then: they're in `lib/networks.js`, one sentence per network.

A browser extension could put the file into the post by itself. One was tried the same day, and set aside: no other app asks people to install something in their browser just to share a picture.

## A phone, step by step

The button says what it does, **Save the picture**, and right under it what comes next: "Then post it from Facebook, WhatsApp or any other app". The steps use the phone's own words for its buttons, and the ones people need first are in view together.

- **An iPhone, a picture:** press and hold it, then **Save to Photos**. It's the newest photo in every app. That menu's own **Share…** sends only an address (`blob:http://192.168…`), useless to anyone else, so the step warns about it.
- **An iPhone, a video:** **Download**, then the small blue arrow beside the address, **Downloads**, and the video. It fills the screen without a single button, and that's where somebody would give up. So the step says that one tap brings the buttons, and that the one at the bottom right has the apps.
- **An iPad, a video:** the same with other places. The arrow is a button of its own at the top right, it isn't blue, and it opens the list at once. The video's share button is at the top right, too.
- **Android:** it's saved at once, and the apps show it among the photos. "Not there? Save it again" comes after the step where people look for it.

The iPhone's and the iPad's steps were followed to the letter in the simulator (iOS 27.2), up to the list of apps. The button names in the other languages are Apple's own, from its system files.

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

- **The picture is the point.** It always gets the card's whole width, and nothing is ever drawn over it. What the shape leaves free takes the words, and the room around them is the picture itself, out of focus and dark.
- **Above it, the topic**, because it's the joke's setup: "Mike turns 40" makes the picture funny to people who weren't there. It can be changed or emptied, since topics are often inside jokes, or name someone.
- **Below it, one line**: *Made in the party game* PicturePlayoff.com. The name is the address, so one small line does both jobs. There's no logo over the picture and no end card on videos: they cost the picture attention, and an end card breaks the loop TikTok and Reels play videos in.
- **Three shapes, named by where they go.** *Post* (1080 × 1350) is the tallest the feeds show whole, *Story* (1080 × 1920) fills a phone's screen, and *Chat* keeps the picture's own shape and size, with a slim strip under it. In a Story, no word goes in the top 13% or the bottom 20%, where the apps draw their own. A picture starts as a Post and a video as a Story, which look right everywhere; after that, each device starts with the shape it used last.

## With the border, or without

The border (the topic and the line) is picked every time the sheet opens, and the choice isn't remembered: the game is free, and shared pictures are how people hear about it. In return it's asked for openly:

- The other choice is as big and as easy to reach, and nothing is worse without the border. It's the original file, untouched, with whatever the AI company put in it.
- What people see in the preview is all there is. Nothing hidden is added to a file, and no link is tracked. The game itself contacts no network: a button opens its site, as if someone had typed the address.
- The address is in one place, `SITE` in `lib/card.js`, for a fork with a site of its own.

## The text

It's in the poster's voice, not an ad's: the topic, what we did ("We each described a picture, AI painted them, and this one won the vote."), then one line with the address. It had three hashtags until 2026-12-26; they read like an ad. Saying that AI painted it also answers what the networks ask. Where only so much fits (280 on X, where Chinese counts double), it leaves out how the game goes, and then the topic.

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
- The whole picture shows for 3 seconds before the camera moves (5 in the game): people scroll on sooner than players do. The video ends 0.8 seconds after the music has rung out, not after the file's silence.
- **An encoder has to prove itself first.** The iPhone simulator's Safari says it encodes H.264 High and Main, takes four frames and never answers. So each kind gets eight frames and 1.2 seconds, and one that goes silent halfway is given up on for a recording.
- **Every file is written by `lib/mp4.js`**, also what a browser recorded: Chrome records in fragments, which some apps refuse or show as 0 seconds long.
- **Safari's two mistakes.** It describes its video as full range when it isn't, which would show it washed out, so that is left out of the file. And it wraps the description of its AAC sound in the descriptors around it.
- Waiting for an encoder with a `MessageChannel` starved it on Safari, and nothing ever finished. The code waits for its `dequeue` event.

## Not tried yet

A real iPhone or iPad (the simulator has no hardware encoder, and none of the networks' apps), any Android phone, the steps on each network's site with someone signed in, **Show me** on Windows and Linux, Safari on a Mac, Edge on Windows, and videos longer than 30 seconds.
