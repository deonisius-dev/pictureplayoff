# Connect the AI to PicturePlayoff

PicturePlayoff uses an AI company to paint everyone's pictures, and you connect it once, on the computer running the game. It takes about 10 minutes. Players never need to do anything: they join with their devices.

What you get from the company is a **key**: a long code that lets PicturePlayoff paint with your account (the companies call it an **API key**). Treat it like a password: it stays on your computer, and players never see it.

**Where to start.** On the home page, press **Set it up now**. The setup page shows the steps on the left and the step you're on at the right. Each step opens the company's page in a new tab; when you come back to the PicturePlayoff tab, the page greets you and checks what you did. If you close the page, it opens at the same step next time.

![The setup page: three steps for Google, the first one open](screenshots/ai-setup.jpg)

**Which company?** The setup page asks first, with Google already picked: most people have a Google account, one key writes the text, paints the pictures and makes the winner videos, and it costs the least. Already use ChatGPT or Grok? Pick **OpenAI** or **Grok (xAI)** instead: you sign in with the account you have, though the game is paid for separately from a ChatGPT or Grok subscription. Each company keeps its own progress, so switching back and forth loses nothing.

**Best of both.** Google writes the best text (the AI players' topics, picture ideas, votes and chat), and OpenAI paints the best pictures. To have both, connect one now and the other later (in **Settings**, **AI settings**, under **API keys**: **Set up OpenAI** or **Set up Google**), then choose Google for **AI text** and OpenAI for **Pictures** under **Which AI does what**. The company you set up last does both jobs until you choose.

**Have your own AI?** A model on your computer or a service you already pay for can do the writing and painting instead, connected by a coding agent: see [Custom AI](CONFIGURATION.md#custom-ai).

**Just want to see how it's played first?** On the home page, press **See how it's played first**: a two-minute sample round with AI characters that come with the game. It's free, and it sets up nothing. Its last step leads to the setup page.

**Switching tabs.** Each company's page opens in a new tab at the top of your browser. To come back, click the tab that says **PicturePlayoff**; the setup page shows a little picture of the tabs to help.

## What it costs

You pay the AI company directly; PicturePlayoff never sees your card and earns nothing from it. A game of 6 players (4 people and 2 AI players) over 4 rounds (a new game's number) costs about:

| Company | A game | How you pay |
| --- | --- | --- |
| Google | about $2 | Money in advance, at least $5 ($10 covers about 5 games). In some countries Google bills monthly instead. |
| OpenAI | about $2.20 | Money in advance, at least $5. Untick **Use auto-reload** so it never charges you again by itself. |
| Grok (xAI) | about $2.40 | Credit bought in advance. |
| ElevenLabs (optional voices and music) | its own credits | A monthly plan: Starter, $6 a month, for several voices and music. |

Winner videos add about $3.70 a game with Google, so they're off until you turn them on in the lobby. The lobby always shows what the game you're setting up will cost.

To be sure you never spend more than you planned, pay in advance (when the balance runs out, the company stops painting until you add more), or set a monthly limit: Google's **Spend** page has **Edit spend cap**, and OpenAI lets you set a monthly limit on the key.

## Google (recommended)

1. **Get your key from Google.** Press **Open Google AI Studio** ([aistudio.google.com/apikey](https://aistudio.google.com/apikey)) and sign in with the Google account you use for Gmail or YouTube. The first time, Google shows its terms: tick the box to agree and press **Continue**. A new account already has a key in the list (in a project called **Default Gemini Project**): press the copy button in its row, which looks like two small squares. Then come back to the PicturePlayoff tab and press **Paste my key**.
   - **No key in the list?** (People who have used Google Cloud before get none.) Press **Create API key**, pick a project under **Choose an imported project** and press **Create key**. Nothing to pick? Open **Projects**, press **Import projects**, pick one and press **Import**, then try again.
   - A key that starts with **AIza** is an old one that may not work any more: make a new one. New keys start with **AQ.**.
2. **Turn on payments, only if Google asks.** Google has no free pictures, so a new account needs a payment card and money paid in advance. Press **Open your Google projects** ([aistudio.google.com/projects](https://aistudio.google.com/projects)). In the row of your key's project, press **Set up billing** (it may say **Set up Prepay**). Pick your country and agree to the terms, leave **This is for an organization** unticked, and fill in your name, address and card. When Google asks how much to pay in advance, $10 covers about 5 games (the least is $5); leave automatic top-ups off. Then come back and press **Check again**.
   - Payments count for one project only: the one your key belongs to.
   - If Google's payment window stays empty, close it, reload the page and try again.
   - Pay for Google AI Pro? It includes $10 of credit a month: in AI Studio, press **Claim monthly credits** ([Google's page](https://aistudio.google.com/docs/google-ai-plans)). Google still asks for $5 paid in advance.
   - With payments on, Google doesn't use your game's words or photos to improve its products ([Google's terms](https://aistudio.google.com/docs/terms)).
3. **The test picture.** The game paints one picture by itself (about 5 cents) to prove that everything works. Then press **Host your first game**.

## OpenAI

OpenAI makes ChatGPT, and a ChatGPT account works here too. A ChatGPT Plus subscription doesn't pay for this, though: the game uses a separate balance.

1. **Make an OpenAI account** at [platform.openai.com/signup](https://platform.openai.com/signup), with your email or with Google, Apple or Microsoft, or log in with your ChatGPT account. If OpenAI asks for an organization name, type your own name; if it asks you to invite your team, skip it. If it offers to make a key or add credits right away, skip that too: the next steps do both.
2. **Add money in advance.** On the billing page ([open it](https://platform.openai.com/settings/organization/billing/overview)), press **Add payment details**, enter your card and choose $10 (the least is $5). **Use auto-reload** starts on: switch it off so it never charges you again by itself.
   - Pay for ChatGPT Pro or Business? Your plan includes API credits every month: claim them in ChatGPT under **Settings**, **Billing**.
3. **Get your key.** On [the key page](https://platform.openai.com/api-keys), press **Create new secret key**, name it PicturePlayoff and leave the rest as it is (if it asks when the key should expire, pick the longest choice). Press **Create secret key**. The first time, OpenAI texts a code to your mobile phone. Press **Copy** right away: OpenAI shows the key only once. Come back and press **Paste my key**.
4. **The test picture.** If OpenAI wants to check your ID before it paints (its "organization verification", with a photo ID), the page says so and offers Google instead.

## Grok (xAI)

xAI makes Grok, and your Grok or X account works here too. Its pages may say **Grok Console** or **SpaceXSI**: it's the same company. A Grok or X subscription doesn't pay for this: the game uses a separate balance.

1. **Sign up and get your key**, in one trip: Grok's sign-up takes the first payment and then shows your key. Press **Open the Grok Console** ([console.x.ai](https://console.x.ai)) and sign up, or sign in with the account you use for Grok or X. Asked to name your team? Keep **Personal**, pick any answer under **What best describes you?** and press **Continue**. Under **Choose your plan**, pick **Explore** ($5) or type $10, untick **Auto top-up**, press **Checkout** and pay with your card. On the last page, press **Copy API key**: it's shown only once. Come back and press **Paste my key**.
   - **Already have an account?** On the [API Keys page](https://console.x.ai/team/default/api-keys), press **Create API Key** (if it asks you to add credits first, $5 is enough), then **Copy**.
2. **Add money, only if your balance is empty.** On the [billing page](https://console.x.ai/team/default/billing), press **Add credits**, choose $10 and pay with your card. Leave automatic top-ups off. Then come back and press **Check again**.
3. **The test picture.**

## ElevenLabs (voices and music)

Voices and music are optional. When you turn on **AI voices** or **Music** in the lobby, its **Set up ElevenLabs** button opens the setup page for ElevenLabs, and **Back to your game** takes you back.

1. **Make an ElevenLabs account** at [elevenlabs.io/app/sign-up](https://elevenlabs.io/app/sign-up). **Sign up with Google** is the quickest.
2. **Choose the Starter plan** on the [plans page](https://elevenlabs.io/app/subscription), $6 a month. Each AI character keeps a voice of its own: Starter keeps 10 voices, the free plan only 3, and the free plan makes no music for the game.
3. **Get your key.** On the [key page](https://elevenlabs.io/app/developers/api-keys), press **Create Key**, name it PicturePlayoff and switch **Restrict Key** off. Press **Copy**: ElevenLabs shows the key only once. Come back and press **Paste my key**. The game checks it by reading one word aloud.

   Prefer a key that can do only what the game needs? Leave **Restrict Key** on and set **Text to Speech**, **Voice Generation** and **Music Generation** to **Access**, **Voices** to **Write** and **User** to **Read**.

## Pasting your key

- **Paste my key** reads what you copied. Your browser may ask to allow this: press **Allow**. Or click in the box and press **Ctrl + V** (on a Mac, **⌘ + V**). Pasting anywhere on the setup page works too.
- The key's shape tells which company it's from, so a key pasted on the wrong company's page is saved for the right one.
- The key is checked at once with one tiny request. A key the company doesn't accept isn't saved, and the page says why.

## When something goes wrong

The setup page, the home page and, during a game, the host's screen say what happened in one sentence, with the button that fixes it.

| What the screen says | What to do |
| --- | --- |
| "Google didn't accept this key. It may be cut short…" | Go back to the company's page, press **Copy** again and paste the whole key. |
| "Your key works, but Google paints pictures only after you add a payment card." | **Open the payment page**, add a card, then **Check again**. |
| "Your balance has run out" or "is empty" | **Add money** at the company, then try again. Nobody's picture is lost. |
| "Your spending limit is reached" | Raise the limit at the company, or wait until next month. |
| "OpenAI wants to check your ID…" | Do the check at OpenAI, or press **Use Google instead**. |
| "… isn't offered in your country" | Press **Use another company**. |
| "… is busy right now" | Wait a minute and try again. |

**Lost the full key?** The companies show the whole key only once. Make a new key on their page and paste it into PicturePlayoff. To change a key later, open **Settings → AI settings** and press **Replace key** or **Fix it** beside it; **Check it** tries a saved key again.
