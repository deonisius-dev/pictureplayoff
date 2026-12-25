// The setup page's companies (screens/setup.js): what each one does for the game, its steps, and the pages of its
// website that each step and each problem opens. Every step is one trip to the company's website, told in small steps
// in our words (five at most), with the company's own button names in bold so people can find them there; what only
// some people meet goes in a fold (`more`). Google is the newcomer's road and writes the best text; OpenAI paints the
// best pictures (with both connected, Settings picks which AI does what). OpenAI and Grok are also for people who
// already use them; ElevenLabs (voices and music) is set up from the lobby, when someone turns those on. A payment step
// with `payWhenAsked` only counts once the company asks for money: Google's free tier writes but never paints, and
// Grok's sign-up takes the first payment before it shows the key.
import { t, tm, tp } from "../lib/i18n.js";

export const PLAY_COMPANIES = ["google", "openai", "xai"];
export const RECOMMENDED = "google";

export const COMPANIES = {
  google: {
    name: "Google",
    site: "Google AI Studio",
    icon: "sparkle",
    steps: ["key", "pay", "picture"],
    payWhenAsked: true,
    pages: {
      key: "https://aistudio.google.com/apikey",
      pay: "https://aistudio.google.com/projects",
      spend: "https://aistudio.google.com/spend",
      credits: "https://aistudio.google.com/docs/google-ai-plans",
    },
    powers: () => t("Writes the best text, paints pictures and makes winner videos."),
    choice: () => t("Sign in with your Google account. Writes the best text. About $2 a game, paid in advance. Also makes winner videos."),
    pick: () => t("Recommended: best for text, costs the least"),
    why: () => tm("<strong>Most people already have a Google account</strong>, the one for Gmail or YouTube. Google writes the best text, costs the least (about $2 a game) and also makes winner videos."),
  },
  openai: {
    name: "OpenAI",
    site: "OpenAI Platform",
    icon: "palette",
    steps: ["account", "pay", "key", "picture"],
    pages: {
      account: "https://platform.openai.com/signup",
      pay: "https://platform.openai.com/settings/organization/billing/overview",
      key: "https://platform.openai.com/api-keys",
      verify: "https://platform.openai.com/settings/organization/general",
      spend: "https://platform.openai.com/settings/organization/limits",
    },
    powers: () => t("Writes text and paints the best pictures."),
    choice: () => t("Paints the best pictures. About $2.20 a game, paid in advance (at least $5). A ChatGPT subscription doesn't cover it. May ask for an ID check before it paints."),
    pick: () => t("Best for pictures. For people who already use ChatGPT"),
    why: () => tm("<strong>OpenAI paints the best pictures.</strong> Already use ChatGPT? You sign in with the same account. The game is paid for separately, about $2.20 a game: ChatGPT Plus doesn't cover it."),
  },
  xai: {
    name: "xAI",
    site: "Grok Console",
    icon: "image",
    steps: ["key", "pay", "picture"],
    payWhenAsked: true,
    pages: {
      account: "https://console.x.ai",
      pay: "https://console.x.ai/team/default/billing",
      key: "https://console.x.ai/team/default/api-keys",
    },
    powers: () => t("Writes text, paints pictures and makes winner videos."),
    choice: () => t("About $2.40 a game, paid in advance. Also makes winner videos."),
    pick: () => t("For people who already use Grok"),
    why: () => tm("<strong>Already use Grok?</strong> You sign in with the same account. The game is paid for separately, about $2.40 a game: a Grok or X subscription doesn't cover it. It also makes winner videos."),
  },
  elevenlabs: {
    name: "ElevenLabs",
    site: "ElevenLabs",
    icon: "mic",
    steps: ["account", "plan", "key"],
    pages: {
      account: "https://elevenlabs.io/app/sign-up",
      plan: "https://elevenlabs.io/app/subscription",
      key: "https://elevenlabs.io/app/developers/api-keys",
    },
    powers: () => t("Gives AI characters voices, and every picture its own music."),
    choice: () => "",
  },
};

export const companyName = (id) => COMPANIES[id]?.name || id;

// A company's title in the choice of companies: OpenAI and Grok get the name people know them by. `short`: the
// setup page's own choice, which says the rest underneath.
export function companyTitle(id, { short = false } = {}) {
  if (id === "openai") return short ? "OpenAI" : t("OpenAI (the makers of ChatGPT)");
  if (id === "xai") return t("Grok (xAI)");
  return companyName(id);
}

// One step of a company: its name in the list of steps, how long it takes, what it says and the page it opens.
// `lines` are its small steps; `more` folds away what only some people meet; `tips` sit under its button. The test
// picture has no page: the game paints it.
export function stepText(company, step) {
  const pages = COMPANIES[company].pages;
  const minutes = (count) => tp("About {count} minute", "About {count} minutes", count);
  if (step === "picture") {
    return { label: t("Paint a test picture"), time: t("About 30 seconds, done for you"), title: t("Paint a test picture"),
      lead: t("The game paints one picture by itself. It proves that painting works and costs about 5 cents.") };
  }
  if (company === "google") {
    if (step === "key") {
      return {
        label: t("Get your key from Google"), time: minutes(3), title: t("Get your key from Google"), page: pages.key,
        button: t("Open Google AI Studio"),
        lead: tm("A key is a long code that lets PicturePlayoff paint with your Google account. Google calls it an <em>API key</em>."),
        lines: [
          t("Press the button below. Google AI Studio opens in a new tab."),
          t("Sign in with your Google account, the one you use for Gmail or YouTube."),
          tm("The first time, Google shows its terms: tick the box to agree, then press <b>Continue</b>."),
          t("You'll see a list of keys. A new account already has one: press the copy button in its row (it looks like two small squares)."),
          tm("Come back to this tab and press <b>Paste my key</b>."),
        ],
        more: {
          label: t("No key in the list?"),
          lines: [
            tm("Press <b>Create API key</b> at the top right."),
            tm("Under <b>Choose an imported project</b>, pick a project, then press <b>Create key</b>. Copy the new key."),
            tm("Nothing to pick? Open <b>Projects</b> on the left, press <b>Import projects</b>, pick one and press <b>Import</b>. Then try again."),
            t("A key that starts with AIza is an old one that may not work any more: make a new one."),
          ],
        },
      };
    }
    return {
      label: t("Turn on payments"), time: t("About 5 minutes, if Google asks"), title: t("Turn on payments"),
      page: pages.pay, button: t("Open your Google projects"),
      lead: t("Google paints pictures only for accounts that pay: a card, and at least $5 paid in advance. $10 covers about 5 games."),
      lines: [
        t("Press the button below. Your list of projects opens."),
        tm("In the row of your key's project (a new account has one, <b>Default Gemini Project</b>), press <b>Set up billing</b>. It may say <b>Set up Prepay</b>."),
        tm("Pick your country and agree to the terms. Leave <b>This is for an organization</b> unticked, then fill in your name, address and card."),
        t("When Google asks how much to pay in advance, choose $10 (the least is $5). Leave automatic top-ups off."),
        tm("Come back to this tab and press <b>Check again</b>: the game paints its test picture."),
      ],
      tips: [
        tm('Want a monthly limit too? On <a href="{url}" target="_blank" rel="noopener noreferrer">Google\'s Spend page</a>, press <b>Edit spend cap</b>.', { url: pages.spend }),
        tm("Pay for Google AI Pro? It includes $10 of credit a month: in AI Studio, press <b>Claim monthly credits</b>. Google still asks for $5 in advance."),
        t("If Google's payment window stays empty, close it, reload the page and try again."),
      ],
    };
  }
  if (company === "openai") {
    if (step === "account") {
      return {
        label: t("Make an OpenAI account"), time: minutes(3), title: t("Make an OpenAI account"), page: pages.account,
        button: t("Open OpenAI's sign-up page"),
        lead: t("OpenAI makes ChatGPT. Already use ChatGPT? Its account works here too."),
        lines: [
          t("Press the button below. OpenAI's page opens in a new tab."),
          t("Sign up with your email, or with Google, Apple or Microsoft. Already use ChatGPT? Log in with that account instead."),
          t("If OpenAI asks for an organization name, type your own name. If it asks you to invite your team, skip it."),
          t("If it offers to make a key or add credits right away, skip it for now: the next steps do both."),
          tm("When you're signed in, come back to this tab and press <b>Done</b>."),
        ],
      };
    }
    if (step === "pay") {
      return {
        label: t("Add money in advance"), time: minutes(3), title: t("Add money in advance"), page: pages.pay,
        button: t("Open OpenAI billing"),
        lead: t("OpenAI paints only with money paid in advance, apart from any ChatGPT subscription. $10 covers about 3 games (the least is $5)."),
        lines: [
          t("Press the button below."),
          tm("Press <b>Add payment details</b> and enter your card."),
          t("Choose how much to add: $10 is plenty to start."),
          tm("Switch <b>Use auto-reload</b> off (it starts on), so OpenAI never charges your card again by itself."),
          tm("Confirm, then come back to this tab and press <b>Done</b>."),
        ],
        tips: [
          tm("Pay for ChatGPT Pro or Business? Your plan includes API credits every month: claim them in ChatGPT under <b>Settings</b>, <b>Billing</b>, then press <b>Done</b> here."),
        ],
      };
    }
    return {
      label: t("Get your key from OpenAI"), time: minutes(2), title: t("Get your key from OpenAI"), page: pages.key,
      button: t("Open OpenAI's key page"),
      lead: tm("A key is a long code that lets PicturePlayoff paint with your OpenAI account. OpenAI calls it a <em>secret key</em>."),
      lines: [
        t("Press the button below. OpenAI's page opens in a new tab."),
        tm("Press <b>Create new secret key</b>. Name it PicturePlayoff and leave the rest as it is. If it asks when the key should expire, pick the longest choice."),
        tm("Press <b>Create secret key</b>. The first time, OpenAI texts a code to your mobile phone to check it's you."),
        tm("Press <b>Copy</b> right away: OpenAI shows the key only once."),
        tm("Come back to this tab and press <b>Paste my key</b>."),
      ],
    };
  }
  if (company === "xai") {
    if (step === "key") {
      return {
        label: t("Sign up and get your key"), time: minutes(5), title: t("Sign up and get your key"), page: pages.account,
        button: t("Open the Grok Console"),
        lead: tm("xAI makes Grok. Its sign-up takes your first payment, then shows your key: a long code that lets PicturePlayoff paint with your account. Its pages may say <em>Grok Console</em> or <em>SpaceXSI</em>."),
        lines: [
          t("Press the button below. The Grok Console opens in a new tab."),
          t("Sign up, or sign in with the account you use for Grok or X."),
          tm("Asked to name your team? Keep <b>Personal</b>, pick an answer under <b>What best describes you?</b> and press <b>Continue</b>."),
          tm("Under <b>Choose your plan</b>, pick <b>Explore</b> ($5) or type $10, and untick <b>Auto top-up</b>. Press <b>Checkout</b> and pay with your card."),
          tm("On the last page, press <b>Copy API key</b>: it's shown only once. Then come back to this tab and press <b>Paste my key</b>."),
        ],
        more: {
          label: t("Already have an account?"),
          lines: [
            tm('Open <a href="{url}" target="_blank" rel="noopener noreferrer">the API Keys page</a> and press <b>Create API Key</b>. If it asks you to add credits first, $5 is enough.', { url: pages.key }),
            tm("Press <b>Copy</b>: the key is shown only once."),
          ],
        },
      };
    }
    return {
      label: t("Add money"), time: t("Only if your balance is empty"), title: t("Add money to your account"), page: pages.pay,
      button: t("Open xAI billing"),
      lead: t("xAI paints only with credit bought in advance. $10 covers about 3 games."),
      lines: [
        t("Press the button below."),
        tm("Press <b>Add credits</b>, choose $10 and pay with your card. Leave automatic top-ups off."),
        tm("Come back to this tab and press <b>Check again</b>: the game paints its test picture."),
      ],
    };
  }
  // ElevenLabs
  if (step === "account") {
    return {
      label: t("Make an ElevenLabs account"), time: minutes(3), title: t("Make an ElevenLabs account"), page: pages.account,
      button: t("Open ElevenLabs' sign-up page"),
      lead: t("ElevenLabs gives the AI characters their voices and every picture its music."),
      lines: [
        t("Press the button below. ElevenLabs' page opens in a new tab."),
        tm("Press <b>Sign up with Google</b>, or use your email."),
        tm("When you're signed in, come back to this tab and press <b>Done</b>."),
      ],
    };
  }
  if (step === "plan") {
    return {
      label: t("Choose the Starter plan"), time: minutes(2), title: t("Choose the Starter plan"), page: pages.plan,
      button: t("Open ElevenLabs plans"),
      lead: t("Each AI character keeps a voice of its own, and music needs a paid plan. Starter costs $6 a month and keeps 10 voices. The free plan keeps 3 and makes no music for the game."),
      lines: [
        t("Press the button below."),
        tm("Choose <b>Starter</b> and pay for it."),
        tm("Then come back to this tab and press <b>Done</b>."),
      ],
    };
  }
  return {
    label: t("Get your key from ElevenLabs"), time: minutes(2), title: t("Get your key from ElevenLabs"), page: pages.key,
    button: t("Open ElevenLabs' key page"),
    lead: tm("A key is a long code that lets PicturePlayoff use your ElevenLabs account. ElevenLabs calls it an <em>API key</em>."),
    lines: [
      t("Press the button below. ElevenLabs' page opens in a new tab."),
      tm("Press <b>Create Key</b>, name it PicturePlayoff and switch <b>Restrict Key</b> off."),
      tm("Press <b>Copy</b>: ElevenLabs shows the key only once. Then come back to this tab."),
    ],
  };
}

// The company's page that fixes a problem the server named (providers/problems.py), and the button's words.
export function problemFix(company, problem) {
  const pages = COMPANIES[company]?.pages || {};
  const open = (page, label) => (page ? { page, label } : null);
  switch (problem) {
    case "wrong_key":
    case "no_access":
      return open(pages.key, t("Open the key page"));
    case "no_payment":
      return company === "elevenlabs" ? open(pages.plan, t("Open ElevenLabs plans")) : open(pages.pay, t("Open the payment page"));
    case "no_balance":
      return company === "elevenlabs" ? open(pages.plan, t("Open ElevenLabs plans")) : open(pages.pay, t("Add money"));
    case "spend_limit":
      return open(pages.spend || pages.pay || pages.key, t("Open the limits page"));
    case "verify_identity":
      return open(pages.verify || pages.pay, t("Start the check"));
    case "verify_phone":
      return open(pages.pay, t("Open the payment page"));
    default:
      return null;
  }
}
