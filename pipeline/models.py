from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

SEED = 42

# Конфигурации используются и для сборки модели, и для MLflow lineage.
CONFIGS = {
    "baseline": {"features": "word-tfidf-v1", "word_ngrams": [1, 1],
                 "classifier": "LogisticRegression", "C": 1.0, "max_iter": 500},
    "stable": {"features": "word-char-tfidf-v2", "word_ngrams": [1, 2],
                  "char_ngrams": [3, 5], "classifier": "LogisticRegression",
                  "C": 2.0, "max_iter": 500},
    "candidate": {"features": "char-tfidf-v3", "char_ngrams": [3, 4],
                  "classifier": "LogisticRegression", "C": 1.0, "max_iter": 500},
}


def build_model(name: str) -> Pipeline:
    cfg = CONFIGS[name]
    features = []
    if "word_ngrams" in cfg:
        features.append(("words", TfidfVectorizer(
            ngram_range=tuple(cfg["word_ngrams"]), sublinear_tf=True)))
    if "char_ngrams" in cfg:
        features.append(("chars", TfidfVectorizer(
            analyzer="char_wb", ngram_range=tuple(cfg["char_ngrams"]),
            sublinear_tf=True)))
    vectorizer = features[0][1] if len(features) == 1 else FeatureUnion(features)
    classifier = LogisticRegression(C=cfg["C"], max_iter=cfg["max_iter"],
                                    random_state=SEED)
    return Pipeline([("features", vectorizer), ("classifier", classifier)])
