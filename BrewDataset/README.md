# BrewDataset (Commercial-Safe Layout)

Every completed brew + tasting session is stored in an isolated directory:

```text
BrewDataset/
└── <brew_id>/
    ├── video.mp4
    ├── keyframes/
    │   ├── bloom_peak.jpg
    │   ├── mid_pour.jpg
    │   └── spent_bed.jpg
    ├── brew_graph.json
    └── sensory_log.json
```

Raw media and annotations from non-commercial benchmarks (e.g., `ramblr/BARISTA`, CC BY-NC 4.0) must never be exported into `BrewDataset/`.
