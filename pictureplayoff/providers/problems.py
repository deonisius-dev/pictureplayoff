"""What stands between a key and the game, in plain words.

Each provider reads its company's error replies into one of the problems in ``base.PROBLEMS`` (``ProviderError.problem``
and ``KeyCheck.problem``). This module turns a problem into the sentence people see: on the setup page, on Home, on an
AI character's page and on the host's game screen. Every sentence is fixed English text (a ``Msg`` without values), so
it is translated for each viewer and still translates when read back from the database (``i18n.stored``).

The browser knows each problem's fix (the button and the company's page it opens): ``static/js/screens/setup-services.js``.
"""

from __future__ import annotations

from ..i18n import Msg
from .base import (
    BUSY,
    NO_ACCESS,
    NO_BALANCE,
    NO_PAYMENT,
    NOT_IN_COUNTRY,
    SPEND_LIMIT,
    UNREACHABLE,
    VERIFY_IDENTITY,
    VERIFY_PHONE,
    WRONG_KEY,
    ContentBlocked,
)

SENTENCES: dict[tuple[str, str], Msg] = {
    # Google (Gemini)
    ("google", WRONG_KEY): Msg("Google didn't accept this key. It may be cut short: copy it again on Google's page and paste it here."),
    ("google", NO_PAYMENT): Msg("Your key works, but Google paints pictures only after you add a payment card."),
    ("google", NO_BALANCE): Msg("Your Google balance has run out. Add money on Google's page, then try again."),
    ("google", SPEND_LIMIT): Msg("Your Google spending limit for this month is reached. Raise it on Google's page, or wait until next month."),
    ("google", VERIFY_IDENTITY): Msg("Google wants to check who you are first. Follow the steps on Google's page, then try again."),
    ("google", VERIFY_PHONE): Msg("Google wants to check your phone before free use. Turning on payments skips this check."),
    ("google", NOT_IN_COUNTRY): Msg("Google's AI isn't offered in your country. Try another company."),
    ("google", NO_ACCESS): Msg("Google refused this key. Make a new key on Google's page and paste it here."),
    ("google", BUSY): Msg("Google is busy right now. Try again in a minute."),
    ("google", UNREACHABLE): Msg("PicturePlayoff couldn't reach Google. Check this computer's internet connection, then try again."),
    # OpenAI
    ("openai", WRONG_KEY): Msg("OpenAI didn't accept this key. It may be cut short: copy it again on OpenAI's page and paste it here."),
    ("openai", NO_PAYMENT): Msg("OpenAI needs money paid in advance first. Add it on OpenAI's page, then try again."),
    ("openai", NO_BALANCE): Msg("Your OpenAI balance is empty. Add money on OpenAI's page, then try again."),
    ("openai", SPEND_LIMIT): Msg("Your OpenAI spending limit is reached. Raise it on OpenAI's page, or wait until next month."),
    ("openai", VERIFY_IDENTITY): Msg("OpenAI wants to check your ID before it paints pictures. You can do that on OpenAI's page, or use Google instead."),
    ("openai", NOT_IN_COUNTRY): Msg("OpenAI isn't offered in your country. Try another company."),
    ("openai", NO_ACCESS): Msg("OpenAI refused this key: it may be restricted. Make a new key with All permissions and paste it here."),
    ("openai", BUSY): Msg("OpenAI is busy right now. Try again in a minute."),
    ("openai", UNREACHABLE): Msg("PicturePlayoff couldn't reach OpenAI. Check this computer's internet connection, then try again."),
    # xAI (Grok)
    ("xai", WRONG_KEY): Msg("xAI didn't accept this key. It may be cut short: copy it again on xAI's page and paste it here."),
    ("xai", NO_PAYMENT): Msg("xAI needs credit bought in advance first. Buy it on xAI's page, then try again."),
    ("xai", NO_BALANCE): Msg("Your xAI credit is used up. Buy more on xAI's page, then try again."),
    ("xai", SPEND_LIMIT): Msg("Your xAI spending limit is reached. Raise it on xAI's page, then try again."),
    ("xai", NOT_IN_COUNTRY): Msg("xAI isn't offered in your country. Try another company."),
    ("xai", NO_ACCESS): Msg("This xAI key can't use the models the game needs. Make a new key with access to all models and paste it here."),
    ("xai", BUSY): Msg("xAI is busy right now. Try again in a minute."),
    ("xai", UNREACHABLE): Msg("PicturePlayoff couldn't reach xAI. Check this computer's internet connection, then try again."),
    # ElevenLabs (voices and music)
    ("elevenlabs", WRONG_KEY): Msg("ElevenLabs didn't accept this key. It may be cut short: copy it again on ElevenLabs' page and paste it here."),
    ("elevenlabs", NO_PAYMENT): Msg("This needs a paid ElevenLabs plan: Starter or bigger."),
    ("elevenlabs", NO_BALANCE): Msg("Your ElevenLabs credits for this month are used up. Wait for next month's, or choose a bigger plan."),
    ("elevenlabs", SPEND_LIMIT): Msg("This ElevenLabs key has reached its credit limit. Raise it on ElevenLabs' page, or make a new key."),
    ("elevenlabs", NOT_IN_COUNTRY): Msg("ElevenLabs isn't offered in your country."),
    ("elevenlabs", NO_ACCESS): Msg("This ElevenLabs key isn't allowed to do everything the game needs. Make a new key with Restrict Key switched off and paste it here."),
    ("elevenlabs", BUSY): Msg("ElevenLabs is busy right now. Try again in a minute."),
    ("elevenlabs", UNREACHABLE): Msg("PicturePlayoff couldn't reach ElevenLabs. Check this computer's internet connection, then try again."),
}

# The setup page's own checks: a key whose shape belongs to no company we know, one too short to be whole, and one
# for an AI company the game doesn't work with (Anthropic's "sk-ant-").
UNKNOWN_SHAPE = Msg("Which company is this key from?")
CUT_SHORT = Msg("This key looks cut short. Copy the whole key and paste it again.")
OTHER_COMPANY = Msg("That key is for another AI company. PicturePlayoff works with keys from Google, OpenAI, xAI and ElevenLabs.")


def sentence(provider: str, problem: str) -> Msg | None:
    """The plain sentence for a company's problem, or None when there's none for it."""
    return SENTENCES.get((provider, problem))


def explain(error: BaseException | str, provider: str) -> str:
    """What to show for a failed request: the plain sentence when the provider said what stands in the way, else its
    own message (already safe to show). A safety refusal keeps its own words: they say what to change."""
    problem = getattr(error, "problem", "")
    if problem and not isinstance(error, ContentBlocked):
        plain = sentence(provider, problem)
        if plain is not None:
            return plain
    return error if isinstance(error, str) else str(error)
