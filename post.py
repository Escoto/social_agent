import os

import tweepy

from post_history import contains_link, load_recent_posts, record_published_post, was_posted

def x_post(tweet: str, *, source_url: str | None = None):
    if contains_link(tweet):
        raise RuntimeError("X publishing is text only. Remove the link from the post text.")
    if was_posted(tweet, load_recent_posts()):
        print("Skipped. This post is already in the recent history.")
        return

    credentials = {
        field: os.getenv(f"X_POSTING_{field.upper()}", "").strip()
        for field in ("consumer_key", "consumer_secret", "access_token", "access_token_secret")
    }
    missing = [f"X_POSTING_{field.upper()}" for field, value in credentials.items() if not value]
    if missing:
        raise RuntimeError(f"Missing X credentials in the environment: {', '.join(missing)}.")
    client = tweepy.Client(**credentials)

    # Post a tweet using v2 endpoint
    try:
        client.create_tweet(text=tweet)
    except tweepy.TweepyException as exc:
        if isinstance(exc, tweepy.HTTPException) and exc.response.status_code == 402:
            raise RuntimeError(
                "X rejected the post (HTTP 402). Check the API credit balance for "
                "this app at https://console.x.com/ before retrying."
            ) from None
        raise RuntimeError(f"X rejected the post: {exc}") from None

    try:
        record_published_post(tweet, source_url=source_url)
    except (OSError, RuntimeError) as exc:
        raise RuntimeError(
            "X accepted the post, but log.jsonl could not be updated. Check the log before rerunning."
        ) from exc
    print(f"Posted to X:\n{tweet}\n")
