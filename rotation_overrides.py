"""Manual per-card rotation overrides.

Split out of mtg_wallpapers.py so the main script isn't 500+ lines of
per-card data before you reach any actual logic. See the main script's
ROTATE_PORTRAIT_ART_SERIES comment for how automatic detection works;
this dict is only for the cases that detection can't catch (landscape-
shaped art that's upside down, or a direction a correlation check
couldn't call confidently - see tools/audit_art_rotations.py and
tools/uncertain_rotations_needing_visual_check.py for how these were
found and verified).

Keyed by the 8-char id prefix that appears at the end of the
wallpaper's filename ("... 0f7587ed.jpg" -> "0f7587ed"). Value is
degrees to rotate clockwise. Any file matching a key here gets deleted
and re-rendered on the next run automatically (see main() in
mtg_wallpapers.py).
"""

MANUAL_ROTATION_OVERRIDES = {
    "0f7587ed": 180,  # Leonardo, Sewer Samurai (ATMT art series) - art_crop ships upside-down
    "86fa9672": -90,  # Technodrome (ATMT-22, Terry Dodson) - sideways; a dark round silhouette, so the automatic check can't tell (Dec 2026)
    # Batch below: landscape-shaped art_series art_crops with sideways
    # content (same class of bug as Leonardo above, but rotated -90 not
    # 180) - confirmed by fetching the raw art directly for two of these
    # (Aang and Katara, Abrade) and checking the corrected orientation
    # before adding the rest from visual review. All landscape (972x677),
    # so none of these ever hit ROTATE_PORTRAIT_ART_SERIES's height>width
    # check in the first place.
    "97189197": -90,  # Aang and Katara (ATLE-8)
    "dbd2e500": -90,  # Aatchik, Emerald Radiant (ADFT-6)
    "55630bab": -90,  # Abomination, Irradiated Brute (AMSH-11b)
    "34e2cc5c": -90,  # Abrade (AINR-11)
    "83ed4291": -90,  # Absorbing Man and Titania (AMSH-10b)
    "a6d85c4a": -90,  # Abstruse Appropriation (AMH3-12)
    "f9987dad": -90,  # Abundant Growth (AINR-13)
    "1029ca63": -90,  # Abyssal Harvester (AFDN-34)
    "0bf031e9": -90,  # Nissa of Shadowed Boughs (AZNR art series, David Rapoza)
    "4db85502": 180,  # Zealous Lorecaster (ASOS art series) - genuinely upside-down, not sideways
    "782d1c4f": -90,  # Kayla's Command (ABRO art series, Dominik Mayer)
    "53711dcb": -90,  # Karmic Justice (AWOE art series, Matteo Marjoram)
    "3b746117": -90,  # Guardian Naga (ACLB art series, Tom Babbey)
    "f248d8a1": -90,  # Atraxa, Grand Unifier (AONE art series, Anato Finnstark) -
    # audit tool flagged this one "uncertain" (90 vs 270 ambiguous,
    # direction_margin 0.10 < 0.15 threshold), so confirmed by eye instead:
    # fetched the sibling printing's art_crop (e51e5d02, same illustration_id)
    # as a known-good reference and the art_series crop directly - rotating
    # the art_series crop 90 CCW (PIL rotate(90), i.e. override -90 in this
    # dict's clockwise convention) matches the sibling's upright pose exactly.
    # Batch below: automated audit (audit_art_rotations.py) comparing each
    # art_series card's art_crop directly against its sibling printing's own
    # art_crop (same illustration_id - the exact same underlying artwork,
    # not a guessed crop of a bordered card image, which is what made an
    # earlier version of this audit unreliable). Only entries where the tool
    # was confident both that a rotation is needed AND which direction -
    # validated against 7 known-correct cases (6/7 exact match, the 1 miss
    # correctly excluded by the confidence check) plus 15/15 correct across
    # two rounds of random spot-checks against this exact bucket definition.
    # Batch below: the 76 cards left over from that "needs a visual check"
    # bucket (79 minus 2 that got a direct manual confirmation and shipped
    # separately above and 1 already-shipped dup), fully resolved and
    # applied - not hand-waved. The correlation-score tool genuinely
    # couldn't call the 90-vs-270 direction confidently for these (that's
    # why they were held back), so each one was checked by eye instead:
    # fetched the art_crop at all 4 rotations and picked whichever one is
    # actually readable/physically sane - an artist signature or
    # Planeswalker-symbol watermark reading right-side-up and
    # left-to-right (not mirrored, not sideways), or failing that,
    # physical plausibility (buildings/towers upright, water/debris
    # falling down not up, a creature's pose making anatomical sense).
    # 74 of 76 turned out to need the same -90 as the batch above (same
    # root cause: landscape-shaped art_series crop, sideways content).
    # The two exceptions: "5e726740" (Swamp, ADMU-64, Seb McKinnon) needed
    # NO rotation at all - it was a false positive in the original
    # correlation pass, confirmed fine as printed, so it has no entry
    # here. And "7913c9bc" (Consuming Aberration) was checked against a
    # directional cue (a cable/tendril's position relative to the
    # sibling's framing) rather than a signature, since none was visible
    # in that crop - still confirmed, just by a different kind of
    # evidence. See uncertain_rotations_needing_visual_check.py for the
    # original flagged list this batch came from.
    "45fa86a2": -90,  # Urza, Planeswalker (ABRO-42, Ryan Pancoast)
    "85104a1b": -90,  # Krang, the All-Powerful (ATMT-34, Kirokaze)
    "77cca794": -90,  # Razorkin Needlehead (ADSK-39, Loïc Canavaggia)
    "9d721a89": -90,  # Nibelheim Aflame (AFIN-35, Rindo Karasuba)
    "8d48604e": -90,  # Nautiloid Ship (ACLB-80, Piotr Dura)
    "30c2d0e4": -90,  # Breya, Etherium Shaper (AMH3-49, Jack Hughes)
    "c74a6ccf": -90,  # Summon: Esper Ramuh (AFIN-40, Hagiya Kaoru)
    "cbcc9897": -90,  # Jubilation (AECL-48, Vincent Christiaens)
    "611dff23": -90,  # Loki, God of Lies (AMSH-12b, Kieran Yanner)
    "45d32f39": -90,  # Bring to Light (ASOS-54, Tomoyuki Mizufune)
    "1474d79b": -90,  # Omnath, Locus of Mana (ACMM-57, Alex Dos Diaz)
    "8363dac1": -90,  # Plains (ANEO-80, Tomohito)
    "95f6ec9d": -90,  # Cryptolith Rite (AINR-14, Justyna Dura)
    "73d722e3": -90,  # Phoenix Fleet Airship (ATLA-35, Ben Hill)
    "8ee9c533": -90,  # Anthem of Champions (AFDN-47, Ryan Pancoast)
    "2f2d834f": -90,  # Ugin, Eye of the Storms (ATDM-48, Joshua Raphael)
    "5e23325e": -90,  # Kemba, Kha Regent (ACMM-51, Peter Diamond)
    "adbd9e19": -90,  # Junji, the Midnight Sky (ANEO-58, Satoru Senda)
    "a6a55b7d": -90,  # Liliana of the Veil (ADMU-24, Brom)
    "7d40663c": -90,  # Halo Fountain (ASNC-66, Dominik Mayer)
    "e562cd3e": -90,  # Rooftop Storm (AINR-8, Dave Kendall)
    "baa3ef5f": -90,  # Rammas Echor, Ancient Shield (ALTC-15, Matt Stewart)
    "f477e57d": -90,  # Gigantosaurus (AFDN-53, Loïc Canavaggia)
    "f157e2ce": -90,  # Miles Morales (ASPM-35, Ivan Shavrin)
    "6ca96a21": -90,  # Michelangelo, the Heart (ATMT-35, Kirokaze)
    "74033489": -90,  # Tezzeret, Cruel Captain (AEOE-1, Chris Rahn)
    "3b932a33": -90,  # Tragedy Feaster (ASOS-30, Rimas Valeikis)
    "7913c9bc": -90,  # Consuming Aberration (ACLB-22, Domenico Cava)
    "7766331f": -90,  # Pearl-Ear, Imperial Advisor (AMH3-45, Peter Diamond)
    "e566f4cf": -90,  # Teferi, Who Slows the Sunset (AMID-10, Heonhwa)
    "5b2495c8": -90,  # Marvin, Murderous Mimic (ADSK-45, Sam Wolfe Connelly)
    "bf09b0a9": -90,  # Skithiryx, the Blight Dragon (AMOM-71, Kekai Kotaki)
    "fbec8507": -90,  # Zhulodok, Void Gorger (ACMM-71, Lius Lasahido)
    "e9c6ffa8": -90,  # Inversion Behemoth (AMH3-27, Raph Lomotan)
    "90f45a1a": -90,  # Resplendent Angel (ALCI-59, Jorge Gutierrez Garcia)
    "308e4179": -90,  # Uthros, Titanic Godcore (AEOE-34, Adam Paquette)
    "813150f3": -90,  # Tyvar, the Pummeler (ADSK-41, Richard Luong)
    "8b0062bd": -90,  # Satoru Umezawa (ANEO-73, Yoji Shinkawa)
    "0aa1e74b": -90,  # The Destined White Mage (AFIC-3, David Rapoza)
    "95e38f50": -90,  # Demand Answers (AMKM-31, Robin Olausson)
    "bc571ffb": -90,  # Rise of the Dark Realms (AFDN-37, Jorge Jacinto)
    "624ee214": -90,  # Return to Dust (ACMM-34, Dermot Power)
    "f0864d67": -90,  # Angelic Aberration (AMH3-28, Helge C. Balzer)
    "13dea557": -90,  # Ettercap (ACLB-14, Olivier Bernard)
    "68222c07": -90,  # Flare of Duplication (AMH3-38, Isis)
    "61a1c8cb": -90,  # Kozilek, the Broken Reality (AMH3-51, Richard Whitters)
    "33c35ac5": -90,  # Kaya the Inexorable (AKHM-58, Tyler Jacobson)
    "4d67638d": -90,  # Swamp (ABRO-50, Sergey Glushakov)
    "ef969887": -90,  # Ozai, the Phoenix King (ATLA-39, Sidharth Chaturvedi)
    "34626d08": -90,  # Thalia, Guardian of Thraben (AMOM-67, Joshua Alvarado)
    "c1a92400": -90,  # Unauthorized Exit (AMKM-30, Stephen Stark)
    "8b0bf1dd": -90,  # Chatterfang, Squirrel General (AMH2-67, Milivoj Ćeran)
    "0cac1f41": -90,  # Moonshadow (AECL-15, Olivier Bernard)
    "2ae2557b": -90,  # Culling Ritual (ASOS-48, Lenka Šimečková)
    "c171872b": -90,  # Carrion Cruiser (ADFT-39, Ian Jepson)
    "866c4e19": -90,  # Warleader's Call (AMKM-35, Francis Tneh)
    "aa688d0e": -90,  # Campsite Cuisine (AFIC-23, Winona Nelson)
    "723c6c7f": -90,  # Azlask, the Swelling Scourge (AMH3-25, Alexander Mokhov)
    "652ae009": -90,  # Professor Dellian Fel (ASOS-28, Qistina Khalidah)
    "1dee1f36": -90,  # Unnatural Growth (AWOE-75, Francoyovich)
    "5b86e452": -90,  # Kaya, Intangible Slayer (AONE-49, Marta Nael)
    "1370d8b5": -90,  # Fated Clash (AFIC-8, Lius Lasahido)
    "2abcba05": -90,  # Saruman of Many Colors (ALTR-20, Alexander Mokhov)
    "aded015e": -90,  # Guidelight Pathmaker (ADFT-46, Dan Mumford)
    "856b2396": -90,  # Momo's Heist (ATLE-11, Brian Yuen)
    "69614fb1": -90,  # Vnwxt, Verbose Host (ADFT-8, Chris Seaman)
    "6d3909f0": -90,  # Rinoa, Angel Wing (AFIC-9, Lius Lasahido)
    "bf18dca9": -90,  # Chaos Shrine's Black Crystal (AFIC-4, David Rapoza)
    "97fa9543": -90,  # Katara's Reversal (ATLE-2, Fahmi Fauzi)
    "833c6a38": -90,  # Ultimate Spider-Man (ASPM-41, Ivan Shavrin)
    "525d9375": -90,  # Agonizing Remorse (ASTX-70, Robbie Trevino)
    "aa45590a": -90,  # Cultivate (ASTX-80, Jason Felix)
    "82ec652e": -90,  # Mr. Orfeo, the Boulder (ASNC-70, Justin Hernandez)
    "3042d82a": -90,  # Swampbenders (ATLE-4, Fahmi Fauzi)
    "f02fdf8f": -90,  # Deceit (AECL-35, Kev Walker)
    "a53e59a3": 180,  # Expansion Algorithm (ASOS-35, Serena Malyon) - margin 1.448
    "c692e59b": 180,  # Shredder's Technique (ATMT-7, Dominik Mayer) - margin 1.247
    "9a010c89": 180,  # Eclipsed Merrow (AECL-22, Chris Rahn) - margin 1.242
    "41fa0230": 180,  # Martial Coup (AMSH-39, Andreas Zafiratos) - margin 1.196
    "af4d9710": 180,  # Splinter, Hamato Yoshi (ATMT-8, April Prime) - margin 1.133
    "4071292e": 180,  # Command Tower (ASOS-39, Constantin Marin) - margin 1.127
    "6ac78155": 180,  # Heroic Sacrifice (AMSH-31, Lie Setiawan) - margin 1.077
    "e182f867": 180,  # Burrog Barrage (ASOS-15, Christina Kraus) - margin 1.066
    "042ee4fa": 180,  # Hardened Academic (ASOS-18, Vincent Christiaens) - margin 1.056
    "5a9c761d": 180,  # Leatherhead, Iron Gator (ATMT-43, Andrey Kuzinskiy) - margin 1.052
    "5926af99": 180,  # Pursue the Past (ASOS-22, Craig Elliott) - margin 1.023
    "199204f4": -90,  # Forest (AZNR-21, Tianhua X) - margin 1.009
    "9de8de11": -90,  # Mountain (ATLA-53, Maojin Lee) - margin 0.982
    "dc0746d7": 180,  # Champions of the Shoal (AECL-6, Daniel Zrom) - margin 0.975
    "06915fb0": -90,  # Mountain (AFDN-24, Salvatorre Zee Yazzie) - margin 0.966
    "619f6b9b": 180,  # Stoic Grove-Guide (AECL-25, Tran Nguyen) - margin 0.962
    "f230d6a3": 180,  # Morningtide's Light (AECL-2, Mark Poole) - margin 0.956
    "c75a060a": 180,  # Nev, the Practical Dean (ASOS-37, Lie Setiawan) - margin 0.946
    "b5871b95": -90,  # Swamp (AMH3-24, Yohann Schepacz) - margin 0.944
    "97b74d1b": -90,  # Island (ATLA-51, Slawek Fedorczuk) - margin 0.942
    "2e00beec": -90,  # Forest (ABRO-53, Piotr Dura) - margin 0.938
    "b4212c8a": 180,  # Zaffai and the Tempests (ASOS-25, Olivier Bernard) - margin 0.913
    "feef42ff": 90,  # Plains (ATLA-50, Maojin Lee) - margin 0.894
    "b824ef06": 180,  # Moon Girl and Devil Dinosaur (AMSH-14, Zezhou Chen) - margin 0.888
    "ec593c87": -90,  # Island (ABRO-49, Robin Olausson) - margin 0.878
    "c4c6a401": -90,  # Mountain (AMID-79, Dan Mumford) - margin 0.873
    "6d898fb4": -90,  # Mina Harker (AVOW-70, Magali Villeneuve) - margin 0.868
    "4a9d0430": 180,  # Raph & Leo, Sibling Rivals (ATMT-16, Fajareka Setiawan) - margin 0.866
    "dc0f5f99": -90,  # Island (AZNR-12, Tianhua X) - margin 0.866
    "04924997": 180,  # Sally Pride, Lioness Leader (ATMT-3, Andrea Tentori Montalto) - margin 0.865
    "e54dbf0f": -90,  # Plains (ABRO-48, Robin Olausson) - margin 0.864
    "72851a07": -90,  # Yue, the Moon Spirit (ATLA-41, Barbara Rosiak) - margin 0.84
    "ddb11c38": -90,  # Swamp (ABRO-51, Robin Olausson) - margin 0.827
    "6c24040e": -90,  # Mountain (ABRO-52, Sergey Glushakov) - margin 0.824
    "02276975": 180,  # Bebop, Skull & Crossbones (ATMT-42, Benjamin Ee) - margin 0.822
    "779f81a0": 180,  # HULK SMASH! (AMSH-10, Chris Rahn) - margin 0.816
    "d2afba31": -90,  # Wrenn and Seven (AMID-9, Heonhwa) - margin 0.813
    "7f0012de": 180,  # Decorum Dissertation (ASOS-9, Mila Pesic) - margin 0.808
    "c582f73e": 180,  # Ms. Marvel, Kamala Khan (AMSH-5, Smirtouille) - margin 0.808
    "d614903d": -90,  # Swamp (AZNR-14, Slawomir Maniak) - margin 0.808
    "5965aaf5": 180,  # Joined Researchers (ASOS-5, Ryan Pancoast) - margin 0.786
    "cfd05912": -90,  # Treefolk (ALTR-81, Audrey Benjaminsen) - margin 0.781
    "3e6e015d": -90,  # Plains (AZNR-7, Sam Burley) - margin 0.776
    "9308da1d": -90,  # Andúril, Narsil Reforged (ALTC-1, Jason Rainville) - margin 0.771
    "79944866": 180,  # Celestial Reunion (AECL-19, Justin Gerard) - margin 0.768
    "11c9dd2d": 180,  # Power Pack (AMSH-37, Billy Christian) - margin 0.764
    "138d2fa9": -90,  # Flash Photography (AFIC-22, Winona Nelson) - margin 0.764
    "1dc0c1e0": -90,  # Mountain (AVOW-80, Daria Khlebnikova) - margin 0.764
    "24498442": -90,  # Swamp (AMSH-16, Sylvia Liu) - margin 0.763
    "7b4ce41e": -90,  # Thor, Guardian of Midgard (AMSH-3b, Thanh Tuấn) - margin 0.76
    "1bc351e9": 180,  # Protective Response (AECL-3, Gustavo Pelissari) - margin 0.758
    "cc2b2cf5": 180,  # The Wasp, Winsome Avenger (AMSH-32, Raoul Vitale) - margin 0.755
    "6e73a3b5": -90,  # Forest (ATLA-54, Slawek Fedorczuk) - margin 0.751
    "857af47d": -90,  # Mountain (AZNR-16, Sam Burley) - margin 0.751
    "9d959637": 180,  # Call Forth the Tempest (ALTC-19, Campbell White) - margin 0.75
    "7b6728e0": 180,  # Casey Jones, Vigilante (ATMT-28, Florey) - margin 0.746
    "66149677": 180,  # We Say Thee Nay! (AMSH-7, Mateus Manhanini) - margin 0.737
    "3f7f5ce2": -90,  # Swamp (AZNR-13, Sam Burley) - margin 0.736
    "a4feac3c": 180,  # Krang & Shredder (ATMT-31, Daniel Elson) - margin 0.734
    "eee84885": -90,  # The Dead Marshes (ALTR-79, Erikas Perl) - margin 0.732
    "44459465": -90,  # Elspeth Resplendent (ASNC-3, Anna Steinbauer) - margin 0.728
    "6d777ca2": 180,  # Lightning Strike (AMSH-11, Toni Infante) - margin 0.727
    "8535894b": 180,  # Namor the Sub-Mariner (AMSH-6, Chris Rallis) - margin 0.718
    "fe5cea74": 180,  # The Mind Stone (AMSH-3, Volkan Baǵa) - margin 0.718
    "ac2fc7e1": -90,  # Odric, Lunarch Marshal (AINR-1, Cynthia Sheppard) - margin 0.712
    "ce6f7734": -90,  # Plains (AFDN-21, Julian Kok Joon Wen) - margin 0.71
    "47bc147c": 180,  # Bruce Banner (AMSH-4, Tommy Arnold) - margin 0.707
    "781cb53f": -90,  # Arlinn, the Moon's Fury (AMID-2, Anna Steinbauer) - margin 0.704
    "8d8479e7": 180,  # Silvergill Mentor (AECL-10, Iris Compiet) - margin 0.703
    "c6d963cf": 180,  # Captain's Defense (AMSH-41, Mark Spears) - margin 0.701
    "27d3a8eb": -90,  # Falco Spara, Pactweaver (ASNC-67, Jack Hughes) - margin 0.7
    "944b47ec": -90,  # Reclamation Sage (AFDN-45, Andrew Mar) - margin 0.698
    "60a3825f": 180,  # Raphael, Tough Turtle (ATMT-9, Nathaniel Himawan) - margin 0.689
    "dc745de1": -90,  # Ureni of the Unwritten (ATDM-51, Valera Lutfullina) - margin 0.689
    "1b767302": 180,  # Strixhaven Skycoach (ASOS-26, Michal Ivan) - margin 0.679
    "b0cceea8": -90,  # Island (AZNR-11, Anna Steinbauer) - margin 0.676
    "fe504370": -90,  # Jodah, the Unifier (ADMU-49, Barbara Rosiak) - margin 0.673
    "ba520560": -90,  # Mountain (AZNR-17, Adam Paquette) - margin 0.669
    "ab898e72": 180,  # Nashi, Moon Sage's Scion (ANEO-59, Yoshiya) - margin 0.666
    "486a1d40": 180,  # Rhys, the Evermore (AECL-4, Kai Carpenter) - margin 0.663
    "93f366d4": -90,  # Evendo, Waking Haven (AEOE-30, Adam Paquette) - margin 0.66
    "45f8b0d6": -90,  # Plains (AZNR-9, Chris Rahn) - margin 0.658
    "2c5d8f5f": 180,  # Thoughtweft Lieutenant (AECL-26, Matt Stewart) - margin 0.653
    "2cd766e3": 180,  # Aurora Awakener (AECL-40, Matthew Forsythe) - margin 0.652
    "4f4e2381": -90,  # Mishra's Command (ABRO-33, Dominik Mayer) - margin 0.652
    "9aec6f53": -90,  # Forest (AZNR-19, Sam Burley) - margin 0.648
    "b731fce9": -90,  # Astelli Reclaimer (AEOE-36, Benjamin Ee) - margin 0.646
    "ff3cd468": 180,  # Lady Loki, Agent of Chaos (AMSH-33, Marta Nael) - margin 0.644
    "63cf6cd1": 180,  # Wooden Cane (ATMT-46, Zoltan Boros) - margin 0.643
    "6f697670": 180,  # Spectacular Skywhale (ASOS-24, Serena Malyon) - margin 0.642
    "59811a52": -90,  # Fishing Gear (AFIC-20, Winona Nelson) - margin 0.64
    "3ef72fd9": -90,  # Plains (ABRO-47, Sergey Glushakov) - margin 0.638
    "3a58475f": -90,  # Rally the Galadhrim (ALTC-9, Alexander Mokhov) - margin 0.632
    "ab8adb4f": 180,  # Mathemagics (ASOS-8, Liiga Smilshkalne) - margin 0.629
    "520bb85f": -90,  # Azami, Lady of Scrolls (ACMM-52, Grant Griffin) - margin 0.628
    "b281ea0b": 180,  # Pym Particles (AMSH-8, Eli Minaya) - margin 0.627
    "fc593efb": -90,  # Omniscience (AFDN-32, Dominik Mayer) - margin 0.627
    "7453fca0": -90,  # Plains (AVOW-79, Indra Nugroho) - margin 0.618
    "dd75a7ed": -90,  # Herald of Eternal Dawn (AFDN-27, PINDURSKI) - margin 0.613
    "a41cac09": 180,  # Rapier Wit (ASOS-6, Joshua Raphael) - margin 0.608
    "c028cb1b": -90,  # Noctis, Heir Apparent (AFIC-19, Winona Nelson) - margin 0.607
    "b18132eb": -90,  # Sorin the Mirthless (AVOW-1, Martina Fačková) - margin 0.606
    "54e3240d": 180,  # Flashback (ASOS-12, Flavio Greco Paglia) - margin 0.601
    "dee49267": 180,  # Inspired Skypainter (ASOS-38, April Prime) - margin 0.6
    "16894d27": -90,  # Plains (ATDM-30, Sergey Glushakov) - margin 0.598
    "fea88ee7": -90,  # Gandalf the White (ALTR-3, Magali Villeneuve) - margin 0.595
    "0938ecdb": 180,  # Pain 101 (ATMT-6, Thomas Chamberlain-Keen) - margin 0.594
    "1de9502b": 180,  # Leonardo's Technique (ATMT-2, Andreas Zafiratos) - margin 0.594
    "cbe2b698": 180,  # Michelangelo, On the Scene (ATMT-49, Lie Setiawan) - margin 0.593
    "2b38cf00": 180,  # Emeritus of Woe (ASOS-10, Jodie Muir) - margin 0.589
    "7925c516": -90,  # Dracula, Blood Immortal (AVOW-71, Greg Staples) - margin 0.589
    "b500de85": -90,  # Svyelun of Sea and Sky (AMH2-24, Howard Lyon) - margin 0.585
    "29e7e04b": -90,  # Painter's Servant (AECL-53, Ryan Riller) - margin 0.584
    "25189726": -90,  # Plains (ALCI-44, Olga Tereshenko) - margin 0.583
    "87eb45f0": 180,  # Eager Glyphmage (ASOS-3, Cristi Balanescu) - margin 0.58
    "2b19499d": -90,  # Defense of the Heart (AWOE-81, Hisashi Momose) - margin 0.578
    "c570bbd7": 180,  # Dawnhand Eulogist (AECL-14, Evyn Fong) - margin 0.576
    "c8eda89d": -90,  # Lunar Insight (AFDN-31, Julie Dillon) - margin 0.576
    "daad7625": 180,  # Scarlet Witch, Chaotic Avenger (AMSH-38, Solan) - margin 0.576
    "b8fb5f18": -90,  # Balefire Dragon (ACMM-65, Scott M. Fischer) - margin 0.572
    "8a97d574": -90,  # Whispersilk Cloak (ALCI-80, Julian Kok Joon Wen) - margin 0.568
    "9facea92": 180,  # Oracle's Restoration (ASOS-17, Elliot Lang) - margin 0.566
    "1149c841": -90,  # Mists of Lórien (ALTC-11, Alexander Mokhov) - margin 0.565
    "373f9fad": -90,  # Geyadrone Dihada (AMH2-54, Ekaterina Burmak) - margin 0.563
    "c4c11e36": 180,  # Black Widow, Deadly Hunter (AMSH-42, Victor Adame Minguez) - margin 0.563
    "c6761418": 180,  # Interjection (ASOS-4, Anna Pavleeva) - margin 0.562
    "4169a3c8": -90,  # Command Tower (ACMM-47, Donato Giancola) - margin 0.56
    "50a8cca5": 180,  # Lucky the Pizza Dog (AMSH-44, Rudy Siswanto) - margin 0.56
    "728fd3c9": 180,  # Mondo Gecko (ATMT-26, Florey) - margin 0.557
    "c1967b7b": -90,  # Witch-king, Sky Scourge (ALTC-21, Campbell White) - margin 0.557
    "dc2582b4": 180,  # Rain-Slicked Copse (AECL-49, Adam Paquette) - margin 0.556
    "1449f9d9": -90,  # Tamiyo, Field Researcher (ABLB-54, Justin Gerard) - margin 0.555
    "305dd0c7": 180,  # Hercules, Prince of Power (AMSH-13, David Talaski) - margin 0.551
    "1f6d9e08": -90,  # Isengard Unleashed (ALTC-5, Jason Rainville) - margin 0.55
    "26dd7020": -90,  # Forest (ATDM-32, Ron Spencer) - margin 0.549
    "4fbf7730": 180,  # Curious Colossus (AECL-1, Raoul Vitale) - margin 0.549
    "909580ee": -90,  # Transcendent Archaic (ASOS-1, Chris Rahn) - margin 0.549
    "b49034a8": -90,  # Mountain (ANEO-78, Ayami Nakashima) - margin 0.549
    "e9c1ec25": -90,  # Barad-dûr (ALTR-54, Jonas De Ro) - margin 0.546
    "f143c057": -90,  # Intellect Devourer (ACLB-20, Brian Valeza) - margin 0.546
    "97c0d4bc": 180,  # Eternal Student (ASOS-11, Ksenia Kim) - margin 0.542
    "dbaf772d": 180,  # Moment of Reckoning (ASOS-19, Néstor Ossandón Leal) - margin 0.541
    "8a0425c0": -90,  # Titania's Command (ABRO-34, Dominik Mayer) - margin 0.54
    "bc1676f7": 180,  # Donatello, Rad Scientist (ATMT-47, Thomas Chamberlain-Keen) - margin 0.54
    "3dbd4f29": 180,  # The Ooze (ATMT-18, Gabriel Tanko) - margin 0.538
    "c605c13a": -90,  # Ob Nixilis, the Adversary (ASNC-31, Yongjae Choi) - margin 0.537
    "8d8171b4": 180,  # The Vision (AMSH-15, Carissa Susilo) - margin 0.536
    "d2dd45d2": -90,  # Introduction to Prophecy (ASTX-1, Micah Epstein) - margin 0.536
    "a6aed076": -90,  # Dinosaur (ALCI-67, Loïc Canavaggia) - margin 0.535
    "3ee765ab": -90,  # Island (AFDN-22, Adam Paquette) - margin 0.533
    "534179fb": -90,  # Leonardo, Sewer Samurai (ATMT-20, Andrew Griffith) - margin 0.529
    "cdfadc86": -90,  # Petrified Field (AEOE-52, WFlemming Illustration) - margin 0.529
    "d7707c05": -90,  # Thrasta, Tempest's Roar (AMH2-42, Randy Vargas) - margin 0.528; was 180, which left it upside down or sideways (checked by eye, Dec 2026)
    "357beb7b": 180,  # Divergent Equation (ASOS-7, Inkognit) - margin 0.527
    "5c1794a3": -90,  # Morphic Pool (AZNR-32, Steven Belledin) - margin 0.527
    "06102908": 180,  # Sunderflock (AECL-11, Caio Monteiro) - margin 0.526
    "74387e07": 180,  # Bristlebane Outrider (AECL-18, Ryan Pancoast) - margin 0.526
    "b82367a6": 180,  # Don & Leo, Problem Solvers (ATMT-30, Florey) - margin 0.526
    "d84597d1": -90,  # Maralen, Fae Ascendant (AECL-24, Steve Prescott) - margin 0.526
    "d60b5033": 180,  # Crossroads Watcher (AECL-20, Aurore Folny) - margin 0.525
    "8a452799": -90,  # Boosted Sloop (ADFT-47, Gabriel Rubio) - margin 0.524
    "c7484ee4": -90,  # Island (AMID-78, Evan Cagle) - margin 0.524
    "13fe2a20": -90,  # Karmic Justice (AWOE-77, Yakotakos) - margin 0.523
    "63c20d96": -90,  # Chain Devil (ACLB-8, Bartek Fedyczak) - margin 0.523
    "002ad179": -90,  # Clearwater Pathway (AZNR-25, Johannes Voss) - margin 0.522
    "0ee0cdcf": 180,  # Humongous Fungus (ATMT-45, Benjamin Ee) - margin 0.522
    "83b7e195": -90,  # It That Betrays (ACMM-74, Alexander Mokhov) - margin 0.522
    "8eaecd5d": -90,  # Kasmina, Enigma Sage (ASTX-29, Tyler Jacobson) - margin 0.522
    "35a75e5c": -90,  # Scrawling Crawler (AFDN-50, Maxime Minard) - margin 0.521
    "41c42d61": 180,  # Slash, Reptile Rampager (ATMT-10, Andrew Mar) - margin 0.521
    "6777fd16": -90,  # Chase Stein, Runaway (AMSH-43, Jason Pastrana) - margin 0.521
    "c1bf3be6": 180,  # Turtle Van (ATMT-19, Jakob Eirich) - margin 0.521
    "6e2b7d5b": -90,  # The Gitrog Monster (ABLB-52, Nils Hamm) - margin 0.52
    "6e4b083d": 180,  # Super Combo (ATMT-44, Caroline Gariba) - margin 0.52
    "44b650a3": -90,  # Dion, Bahamut's Dominant (AFIN-42, Maji) - margin 0.518
    "e6fd42de": -90,  # Island (ATMT-37, BEMOCS) - margin 0.517
    "5dc03f59": 180,  # Thanos, the Mad Titan (AMSH-2c, Björn Barends) - margin 0.515
    "963f13d9": -90,  # Mountain (AZNR-18, Chase Stone) - margin 0.515
    "2ec41c4e": 180,  # Repel Calamity (ASOS-43, Alex Stone) - margin 0.514
    "2bd8b633": -90,  # Needleverge Pathway (AZNR-27, Noah Bradley) - margin 0.513
    "909e4a6c": -90,  # Fear My Authority (ADSK-49, Steven Belledin) - margin 0.512
    "a2b30343": 180,  # Iceman and Firestar (AMSH-45, Tyler Jacobson) - margin 0.512
    "ba4efbcd": -90,  # Karn, Living Legacy (ADMU-2, rk post) - margin 0.512
    "4a5fb9b4": 180,  # Toph, the First Metalbender (ATLA-49, Barbara Rosiak) - margin 0.511
    "a525272b": 180,  # Sorcerous Squall (ALTC-14, Matt Stewart) - margin 0.511
    "fe2cdfa5": -90,  # Karn, Living Legacy (ADMU-1, Chris Rahn) - margin 0.511
    "489f43f9": -90,  # Sorin of House Markov (AMH3-52, Livia Prima) - margin 0.51
    "41c91b83": -90,  # Negate (ASTX-67, Dominik Mayer) - margin 0.505
    "05e65c68": -90,  # Doubling Season (AWOE-71, Eva Eskelinen) - margin 0.503
    "07f0df42": 180,  # Dig Site Inventory (ASOS-2, Alexandre Honoré) - margin 0.502
    "66731efb": -90,  # Territory Culler (AMH3-11, Tiffany Turrill) - margin 0.502
    "1a86cef1": -90,  # Queza, Augur of Agonies (ASNC-75, Julie Dillon) - margin 0.5
    "2dbcfc20": 180,  # Peerless Samurai (ANEO-63, Yosuke Adachi) - margin 0.499
    "4be163a6": -90,  # Judgment of Alexander (AFIC-14, Erion Makuo) - margin 0.498
    "2f4f2723": -90,  # Secret Identity (ASPM-6, rk post) - margin 0.496
    "8b884b90": -90,  # Blue Dragon (AAFR-73, Steve Prescott) - margin 0.495
    "dc498c1f": 180,  # Captain Marvel, Apex Avenger (AMSH-36, Julie Bell) - margin 0.492
    "c53779b1": -90,  # Search for Dagger (AFIC-18, Erion Makuo) - margin 0.491
    "cf515830": -90,  # Garruk's Uprising (AWOE-72, Harry Conway) - margin 0.491
    "1bb168e6": 180,  # Goblin Glasswright (ASOS-13, David Auden Nash) - margin 0.488
    "8f6b8f36": -90,  # Windswept Heath (AZNR-30, Johannes Voss) - margin 0.488
    "68317c98": 180,  # Illusion Spinners (AECL-8, Zoltan Boros) - margin 0.487
    "806134c8": -90,  # Minsc & Boo, Timeless Heroes (ACLB-38, Andreas Zafiratos) - margin 0.485
    "0e71968d": 180,  # Catharsis (AECL-34, Wayne Reynolds) - margin 0.484
    "d936a994": -90,  # Prismatic Vista (AZNR-35, Sam Burley) - margin 0.48
    "d6ca5b20": -90,  # Phyrexian Vindicator (AONE-65, Shikee) - margin 0.479
    "3802a09a": -90,  # Murkwater Pathway (AZNR-26, Johannes Voss) - margin 0.477
    "4285aae3": -90,  # Amazing Spider-Man (ASPM-36, Lucas Werneck) - margin 0.476
    "97658054": -90,  # Island (ASNC-78, WFlemming Illustration) - margin 0.476
    "b6d2bd88": -90,  # Fynn, the Fangbearer (AMOM-76, GodMachine) - margin 0.476
    "00ca643e": 180,  # Storm of Steel (ATMT-48, Thomas Chamberlain-Keen) - margin 0.475
    "c75bb76f": -90,  # Quilled Greatwurm (AFDN-44, Maxime Minard) - margin 0.475
    "edbb8e06": -90,  # Plains (AVOW-78, Daria Khlebnikova) - margin 0.473
    "a6b2fe00": -90,  # Jetmir, Nexus of Revels (ASNC-68, Julie Dillon) - margin 0.472
    "d5ef49be": -90,  # Geyadrone Dihada (AMH2-53, Aleksi Briclot) - margin 0.472
    "7811c658": 180,  # Fire Covenant (AECL-52, Jeff Miracola) - margin 0.471
    "e37a6777": -90,  # Thraben Inspector (AINR-3, Aurore Folny) - margin 0.47
    "a07386ef": -90,  # Faeburrow Elder (AECL-51, Mark Zug) - margin 0.468
    "4ebf9196": 180,  # Chocobo Camp (AFIC-21, Winona Nelson) - margin 0.466
    "689f14d8": 180,  # Beyond the Quiet (AEOE-38, Serena Malyon) - margin 0.466
    "ecbc7d4c": 180,  # M.O.D.O.K. (AMSH-9, Simon Dominic) - margin 0.464
    "b6149569": 180,  # Black Bolt, Inhuman King (AMSH-35, Irvin Rodriguez) - margin 0.463
    "6351eda4": -90,  # Niko Aris (AKHM-63, Winona Nelson) - margin 0.461
    "161d1277": -90,  # Jace, Mirror Mage (AZNR-1, Tyler Jacobson) - margin 0.459
    "c2a8ed69": -90,  # Arlinn, the Pack's Hope (AMID-1, Anna Steinbauer) - margin 0.459
    "5e1c6432": 180,  # Photon, Mighty Marvel (AMSH-34, Tran Nguyen) - margin 0.457
    "6353eff6": 180,  # Zog, Triceraton Castaway (ATMT-12, Simon Dominic) - margin 0.457
    "e36fffeb": -90,  # Hullbreaker Horror (AINR-5, Antonio José Manzanedo) - margin 0.455
    "e4d46ac7": -90,  # Swamp (ANEO-81, Maiko Aoji) - margin 0.455
    "f74619ee": -90,  # Bramble Sovereign (ACLB-59, Raluca Marinescu) - margin 0.451
    "c26289cb": -90,  # Plains (AOTJ-36, Salvatorre Zee Yazzie) - margin 0.448
    "4df937eb": 180,  # Old-Growth Educator (ASOS-20, Vincent Christiaens) - margin 0.447
    "066139cc": -90,  # Ragavan, Nimble Pilferer (AMOM-74, Magali Villeneuve) - margin 0.443; was 180, which left it upside down or sideways (checked by eye, Dec 2026)
    "24bad11d": 180,  # Thanos, the Mad Titan (AMSH-5c, Björn Barends) - margin 0.441
    "3c83b41f": -90,  # Nefarious Imp (ACLB-19, Konstantin Porubov) - margin 0.44
    "454ffee2": -90,  # Baxter, Exzzperimental Zzientist (ATMT-51, Andrey Kuzinskiy) - margin 0.44
    "cde63eb6": -90,  # Forest (AFDN-25, Piotr Dura) - margin 0.44
    "f5faaeb6": -90,  # Dawnsire, Sunstar Dreadnought (AEOE-27, Jaime Jones) - margin 0.44
    "9c8efaf4": -90,  # As Foretold (AWOE-64, Aeron Ng) - margin 0.439
    "82bfac4e": -90,  # Vivi's Persistence (AFIC-17, Erion Makuo) - margin 0.437
    "8e0f0337": -90,  # Amarant Coral (AFIC-16, Erion Makuo) - margin 0.437
    "983f96e9": 180,  # Raph & Mikey, Troublemakers (ATMT-17, Aaron J. Riley) - margin 0.437
    "7d020f5f": 180,  # Grave Venerations (AECL-46, Omar Rayyan) - margin 0.436
    "70367e3e": -90,  # Nahiri, Heir of the Ancients (AZNR-3, Anna Steinbauer) - margin 0.434
    "e992005c": -90,  # Celestial Colonnade (AEOE-44, Andrew Mar) - margin 0.434
    "c4a45167": -90,  # Y'shtola, Night's Blessed (AFIN-53, Nakamura8) - margin 0.433
    "eae4ce0d": -90,  # Tasha, the Witch Queen (ACLB-76, Brom) - margin 0.432
    "397e0789": -90,  # Grist, the Hunger Tide (AMH2-55, Yongjae Choi) - margin 0.431
    "c37cd99c": -90,  # Mines of Moria (ALTR-56, Lucas Terryn) - margin 0.43
    "d5f13bee": 180,  # Krang, Master Mind (ATMT-4, Narendra Bintara Adi) - margin 0.43
    "dcbcd201": -90,  # Drake Hatcher (AFDN-29, Zoltan Boros) - margin 0.43
    "2ffa06ea": 180,  # North Wind Avatar (ATMT-32, Tyler Walpole) - margin 0.428
    "3d7f5715": 180,  # Spicy Oatmeal Pizza (ATMT-11, Nicholas Gregory) - margin 0.428
    "424a8aa7": -90,  # Swamp (AZNR-15, Adam Paquette) - margin 0.425
    "d2e0d0ac": 180,  # Kitsune's Technique (ATMT-24, William Tempest) - margin 0.425
    "ffa0dd3f": -90,  # Fire Nation Turret (ATLE-3, Fahmi Fauzi) - margin 0.425
    "6cf6c776": -90,  # Nahiri, the Unforgiving (AONE-51, Chase Stone) - margin 0.421
    "0ffc15ba": 180,  # Michelangelo, Game Master (ATMT-13, Eilene Cherie) - margin 0.42
    "555bcc67": -90,  # Koth, Fire of Resistance (AONE-31, Eric Wilkerson) - margin 0.419
    "6bb00859": -90,  # Spider-Woman, Stunning Savior (ASPM-51, Roberta Ingranata) - margin 0.419
    "bd6df1c4": -90,  # Grolnok, the Omnivore (AVOW-77, DZO) - margin 0.418
    "19d439a7": -90,  # Jin-Gitaxias, Progress Tyrant (ANEO-52, Ai Nanahira) - margin 0.417
    "3bea5f49": -90,  # Mold Folk (ACLB-23, Piotr Foksowicz) - margin 0.415
    "ec4c7517": -90,  # Grand Master of Flowers (AAFR-79, Yongjae Choi) - margin 0.414
    "cd84b05e": -90,  # Island (ATMT-38, Gaboleps) - margin 0.413
    "97dc2ea7": 180,  # Blinkmoth Nexus (AEOE-42, Calder Moore) - margin 0.411
    "099ad22d": -90,  # Forest (AMSH-17, Sylvia Liu) - margin 0.41
    "9d3e49c9": -90,  # Mountain (ALCI-45, BEMOCS) - margin 0.408
    "1dfcda36": 180,  # Run Away Together (AECL-9, Annie Stegg) - margin 0.406
    "dcc26e83": -90,  # Fanatical Strength (AMKM-32, Joshua Cairos) - margin 0.406
    "bb114b8e": -90,  # Ancient Gold Dragon (ACLB-5, Todd Lockwood) - margin 0.405
    "135275a1": -90,  # Brainstorm (ASTX-65, Justin Hernandez) - margin 0.404
    "9294c9ee": -90,  # Gray Slaad (ACLB-15, Piotr Foksowicz) - margin 0.404
    "f171b741": -90,  # Plains (ANEO-79, Amayagido) - margin 0.404
    "08b3131e": -90,  # Susur Secundi, Void Altar (AEOE-33, Adam Paquette) - margin 0.401; was 180, which left it upside down or sideways (checked by eye, Dec 2026)
    "621b2ac3": -90,  # Blast Zone (AEOE-48, William Phifer) - margin 0.401
    "37e8c61a": -90,  # Liliana of the Dark Realms (ABLB-51, Javier Charro) - margin 0.4
    "c77cddce": -90,  # Waste Not (AWOE-70, Benjamin Ee) - margin 0.399
    "f4cd53a1": -90,  # Elminster (ACLB-36, Viktor Titov) - margin 0.398
    "1661f505": 180,  # Fabled Passage (ASOS-40, Marina Ortega Lorente) - margin 0.396
    "f14ea338": 180,  # Farseek (AMSH-40, Rimas Valeikis) - margin 0.395
    "a1d06f74": 180,  # Bebop & Rocksteady (ATMT-29, Michael Walsh) - margin 0.394
    "c87ae25b": -90,  # Brilliant Wings (AFIC-13, Erion Makuo) - margin 0.394
    "854704df": -90,  # Mikaeus, the Unhallowed (ACMM-54, Benjamin Ee) - margin 0.393
    "9019c2a8": -90,  # Oko, the Ringleader (AOTJ-29, Magali Villeneuve) - margin 0.393
    "b65952d3": -90,  # Sin, Spira's Punishment (AFIN-36, Ayami Nakashima) - margin 0.393
    "f6902435": -90,  # Doomsday Excruciator (ADSK-38, Jarel Threat) - margin 0.393
    "d09d9228": 180,  # Lattice Library (ASOS-36, Constantin Marin) - margin 0.392
    "de50341a": -90,  # Plains (AZNR-8, Adam Paquette) - margin 0.392
    "ad649c84": -90,  # Deflecting Swat (ACMM-66, Greg Staples) - margin 0.391
    "ae8e3640": 180,  # Team Tactics (AMSH-12, Jake Murray) - margin 0.391
    "5c4b8e1d": -90,  # Kefka, Court Mage (AFIN-46, Rorubei) - margin 0.39
    "d1ac6e20": -90,  # Cultivator Colossus (AINR-15, Nils Hamm) - margin 0.39
    "2d9a5bfd": -90,  # Braska's Final Aeon (AFIN-39, Tomohito) - margin 0.387
    "536b4f84": 180,  # Thirst for Identity (AECL-13, Danny Schwartz) - margin 0.387
    "6656843c": -90,  # Swamp (ATMT-39, Gaboleps) - margin 0.387
    "f816b6f1": -90,  # Swamp (AFDN-23, Steven Belledin) - margin 0.387
    "8622571b": -90,  # Ancient Copper Dragon (ACLB-4, Johan Grenier) - margin 0.384
    "0320c0df": -90,  # Blasphemous Edict (AFDN-35, Dmitry Burmak) - margin 0.381
    "49074a46": -90,  # Rootha, Mastering the Moment (ASOS-34, Lie Setiawan) - margin 0.381
    "8499265b": 180,  # Celestial Colonnade (AZNR-33, Piotr Dura) - margin 0.381
    "b6eb3d30": 180,  # Overwhelming Forces (AOTJ-40, Willem Hampson) - margin 0.381
    "cc4d666e": -90,  # Cascading Cataracts (AEOE-50, Sam Chivers) - margin 0.381
    "3659bc79": -90,  # Mirrorpool (AEOE-51, Ann-Sophie De Steur) - margin 0.38
    "6bcbd515": -90,  # Galadriel, Light of Valinor (ALTC-8, Alexander Mokhov) - margin 0.38
    "9a3e28cf": -90,  # Uncle's Musings (ATLE-12, Brian Yuen) - margin 0.38
    "670b4433": -90,  # Grave Pact (ACMM-38, Kev Walker) - margin 0.379
    "0d2fc1ee": -90,  # Atris, Oracle of Half-Truths (AMOM-78, Jason A. Engle) - margin 0.378
    "3c16e98c": -90,  # Boulderloft Pathway (AZNR-22, Grady Frederick) - margin 0.378
    "64c084b3": -90,  # Greater Auramancy (AWOE-76, Mai Okuma) - margin 0.378
    "3d45831e": -90,  # Untamed Pup (AMID-77, Cabrol) - margin 0.377
    "b4f79018": -90,  # Zevlor, Elturel Exile (ACLB-78, Phil Stone) - margin 0.376
    "94ab0a75": 180,  # Darksteel Mutation (ACMM-31, Richard Kane Ferguson) - margin 0.375
    "32112556": -90,  # Archangel Elspeth (AMOM-1, Cynthia Sheppard) - margin 0.373
    "54be19f5": -90,  # Leyline of Abundance (AWOE-73, BEMOCS) - margin 0.373
    "d338d691": -90,  # Dread Return (ACMM-36, Thomas M. Baxa) - margin 0.373
    "3526c4d3": -90,  # Forest (AVOW-81, Pig Hands) - margin 0.372
    "3ff0d00d": -90,  # Rhystic Study (AWOE-79, Fuzichoco) - margin 0.372
    "0193a123": -90,  # Enduring Innocence (ADSK-46, Kawasumi) - margin 0.371
    "da3faa72": -90,  # Demonic Tutor (ACMM-64, Donato Giancola) - margin 0.371
    "dd8ebc77": -90,  # Bonders' Enclave (AEOE-49, BEMOCS) - margin 0.371
    "c4fa2d18": -90,  # Nova Hellkite (AEOE-40, Micha Huigen) - margin 0.369
    "afdf9d52": -90,  # All-Out Assault (ATDM-50, Joshua Cairos) - margin 0.368
    "77b688b5": -90,  # Galadhrim Brigade (ALTC-12, Alexander Mokhov) - margin 0.366
    "f01703b6": -90,  # Sol Ring (ACMM-70, Mark Poole) - margin 0.366
    "4f542836": -90,  # Mai and Zuko (ATLE-7, Brian Yuen) - margin 0.363
    "b5f5660f": -90,  # Ral Zarek, Guest Lecturer (ASOS-27, Qistina Khalidah) - margin 0.36
    "968e7d4e": -90,  # Tezzeret, Betrayer of Flesh (ANEO-54, Lack) - margin 0.359
    "53dfea79": -90,  # Kaya, Geist Hunter (AVOW-3, Ryan Pancoast) - margin 0.358
    "f71f77aa": -90,  # Golbez, Crystal Collector (AFIN-45, Tetsu Kurosawa) - margin 0.357
    "026c587b": -90,  # Captain Howler, Sea Scourge (ADFT-4, Mark Zug) - margin 0.355
    "61f1eea0": 180,  # Lumaret's Favor (ASOS-16, Mariah Tekulve) - margin 0.355
    "dc49601d": -90,  # Pearl Medallion (AMH3-43, Olena Richards) - margin 0.355
    "2709614c": -90,  # Baral, Chief of Compliance (AMOM-68, Yeong-Hao Han) - margin 0.354
    "4db52c1e": -90,  # Stab Wound (AWOE-69, Shafer Brown) - margin 0.354
    "aab59137": -90,  # Nothic (ACLB-25, Piotr Foksowicz) - margin 0.353
    "1c1535f0": -90,  # Sowing Mycospawn (AMH3-40, Nils Hamm) - margin 0.351
    "2e802b79": -90,  # Galadriel's Dismissal (ALTC-10, Alexander Mokhov) - margin 0.35
    "6d78f29a": -90,  # Myrkul, Lord of Bones (ACLB-73, Mark A. Nelson) - margin 0.347
    "7a1502f5": 90,  # Flumph (AAFR-12, Brian Valeza) - margin 0.346
    "68e71e91": -90,  # Obscura Interceptor (ASNC-74, Erin Vest) - margin 0.345; was 180, which left it upside down or sideways (checked by eye, Dec 2026)
    "69bcb2ea": -90,  # Urza, Lord High Artificer (ACMM-53, Grant Griffin) - margin 0.345
    "a00c2464": -90,  # Jace, the Perfected Mind (AONE-15, Chase Stone) - margin 0.342
    "3e3f37d4": -90,  # Forest (AMID-80, Alayna Danner) - margin 0.34
    "a8438190": 180,  # Splinter's Technique (ATMT-27, Daniel Elson) - margin 0.337
    "65b120d2": 180,  # Mikey & Don, Party Planners (ATMT-15, Gabriel Rubio) - margin 0.336
    "81df0f86": -90,  # Courageous Resolve (ALTC-16, Matt Stewart) - margin 0.335
    "8b28170d": 180,  # Chronicle of Victory (AECL-27, Aldo Domínguez) - margin 0.335
    "91485ae9": -90,  # Champion's Helm (ACMM-45, Paolo Parente) - margin 0.331
    "b9747421": -90,  # Chainer, Dementia Master (ACMM-13, Mark Zug) - margin 0.331
    "2b11c2e9": 180,  # Dakkon, Shadow Slayer (AMH2-48, Richard Kane Ferguson) - margin 0.33
    "1b4a4bb7": -90,  # Heartless Summoning (AINR-9, Jodie Muir) - margin 0.328
    "04347071": -90,  # Contagion Engine (AOTJ-50, Magnus Jansson) - margin 0.327
    "ba67a995": -90,  # Minas Tirith (ALTR-55, Sean Vo) - margin 0.327
    "43256d36": -90,  # Ugin, Eye of the Storms (ATDM-1, Joshua Raphael) - margin 0.326
    "8400e699": 180,  # Celestial Reunion (AECL-42, Serena Malyon) - margin 0.326
    "a6a0546d": -90,  # Sauron, the Dark Lord (ALTR-21, Kieran Yanner) - margin 0.325
    "1962d8ba": -90,  # Sinew Dancer (AONE-66, Kekai Kotaki) - margin 0.324
    "bf6d3f9c": 180,  # Captain America, Wings of Freedom (AMSH-2, Dan Dos Santos) - margin 0.324
    "6846641f": -90,  # Jaya, Fiery Negotiator (ADMU-34, Marta Nael) - margin 0.321
    "b1def29f": -90,  # Ugin's Binding (AMH3-36, Mark Poole) - margin 0.321
    "f4433222": 180,  # Temporal Cleansing (AECL-12, Wylie Beckert) - margin 0.32
    "f3a659f5": -90,  # The Gitrog Monster (AINR-25, Stephen Andrade) - margin 0.319
    "23e93a36": -90,  # Toph, Greatest Earthbender (ATLE-9, Brian Yuen) - margin 0.317
    "76cde06b": -90,  # Exsanguinate (ACMM-37, Scott M. Fischer) - margin 0.317
    "b643088f": -90,  # Death Kiss (ACLB-10, Daren Bader) - margin 0.317
    "e5cc9c4e": 180,  # Mutable Explorer (AECL-21, Wayne Reynolds) - margin 0.315
    "7935ab49": -90,  # Teysa Karlov (ACMM-60, Jack Hughes) - margin 0.314
    "0d89b9a5": -90,  # Zada, Hedron Grinder (AMOM-75, Dominik Mayer) - margin 0.313
    "1d71aa7c": 180,  # M.O.D.O.K., Evil Intellect (AMSH-9b, Kieran Yanner) - margin 0.312
    "15c710c9": -90,  # Vivien on the Hunt (ASNC-22, Jake Murray) - margin 0.311
    "74c40296": -90,  # Ashiok, Wicked Manipulator (AWOE-57, Serena Malyon) - margin 0.31
    "5270dcdf": -90,  # The Ur-Dragon (ACMM-61, Tyler Walpole) - margin 0.309
    "b9608494": -90,  # Hulk, Always Angry (AMSH-2b, Thanh Tuấn) - margin 0.309
    "62d3d1f8": -90,  # Black Widow, Intel Expert (AMSH-4b, Thanh Tuấn) - margin 0.308
    "b338bbae": 180,  # Plains (ATMT-36, Sylvain Sarrailh) - margin 0.308
    "ec6cf8de": -90,  # Karumonix, the Rat King (AONE-70, Flavio Girón) - margin 0.308
    "10527c8f": -90,  # Aeromoeba (AMH2-11, Victor Adame Minguez) - margin 0.307
    "b40dc096": -90,  # Urza's Command (ABRO-31, Dominik Mayer) - margin 0.306
    "d9d3a8ec": -90,  # Tezzeret, Cruel Captain (AEOE-35, Magali Villeneuve) - margin 0.306
    "de6d160a": -90,  # Descendant of Storms (ATDM-2, Lie Setiawan) - margin 0.304
    "9eb33210": -90,  # Grist, Voracious Larva (AMH3-53, Ron Spencer) - margin 0.303
    "e46638aa": -90,  # Errant and Giada (AMOM-59, Shawn Pagels) - margin 0.303
    "08d533f4": -90,  # Valley of Gorgoroth (ALTR-80, Hristo D. Chukov) - margin 0.302
    "5bb74a4c": -90,  # Scavenger Regent (ATDM-45, Allen Douglas) - margin 0.299
    "e4780e56": -90,  # Commander's Plate (ATMT-50, Filipe Pagliuso) - margin 0.299
    "d306e0c4": -90,  # Satya, Aetherflux Genius (AMH3-26, Cosmin Podar) - margin 0.298; was 90, which left it upside down or sideways (checked by eye, Dec 2026)
    "10860eec": -90,  # Rustvine Cultivator (AONE-75, JungShan) - margin 0.296
    "08824fe9": -90,  # Chardalyn Dragon (ACLB-9, Sergey Glushakov) - margin 0.292
    "1d612181": 90,  # Gix's Command (ABRO-32, Dominik Mayer) - margin 0.291
    "8ff581fc": -90,  # Start Your Engines! (ADFT-5, Josiah "Jo" Cameron) - margin 0.287
    "840073f7": -90,  # Yuriko, the Tiger's Shadow (ACMM-62, Zara H) - margin 0.286; was 180, which left it upside down or sideways (checked by eye, Dec 2026)
    "fa204e4f": -90,  # Tekuthal, Inquiry Dominus (AONE-69, Dominik Mayer) - margin 0.285
    "32476fc4": -90,  # Titania, Protector of Argoth (AMH2-43, Iris Compiet) - margin 0.282
    "88300b27": -90,  # Glister Bairn (AECL-23, Nils Hamm) - margin 0.282
    "a11863a7": -90,  # Mordenkainen (AAFR-75, Donato Giancola) - margin 0.282
    "94dcb965": -90,  # Island (ADSK-28, Dan Mumford) - margin 0.279
    "d6c30d60": -90,  # Thanos, the Mad Titan (AMSH-1c, Björn Barends) - margin 0.279; was 90, which left it upside down or sideways (checked by eye, Dec 2026)
    "a58b3a20": -90,  # Ferrafor, Young Yew (AECL-47, Jesper Ejsing) - margin 0.277
    "b8670e49": 180,  # Thanos, the Mad Titan (AMSH-8c, Björn Barends) - margin 0.277
    "76090a45": -90,  # Hidetsugu, Devouring Chaos (ANEO-56, SENNSU) - margin 0.276
    "1fca7a3f": -90,  # Ajani, Sleeper Agent (ADMU-42, Adam Rex) - margin 0.275
    "3112c834": 180,  # Tyvar Kell (AKHM-53, Chris Rallis) - margin 0.275
    "7eb8d77f": -90,  # Summon: Leviathan (AFIN-38, Kota Nakatsubo) - margin 0.274
    "61e3d634": -90,  # Nazgûl Battle-Mace (ALTC-20, Campbell White) - margin 0.272
    "079206ed": 180,  # Glen Elendra's Answer (AECL-7, Sam Guay) - margin 0.271
    "3ac850b0": -90,  # Rottenmouth Viper (ABLB-36, Filip Burburan) - margin 0.269
    "499cc9d6": -90,  # Krallenhorde Howler (AINR-19, Michael Walsh) - margin 0.269
    "b51c4255": -90,  # Caradora, Heart of Alacria (ADFT-3, Yuko Shimizu) - margin 0.269
    "2e1a99a0": -90,  # Beast (AWOE-56, Vincent Christiaens) - margin 0.268
    "837a0a26": -90,  # Seifer, Balamb Rival (AFIC-10, Lius Lasahido) - margin 0.267
    "a064131a": -90,  # Ignoble Hierarch (AECL-50, Victor Adame Minguez) - margin 0.267
    "0883a8dd": -90,  # Sorin, Imperious Bloodlord (AINR-18, Martina Fačková) - margin 0.265
    "b2fce0c8": -90,  # Young Blue Dragon (ACLB-27, Tuan Duong Chu) - margin 0.265
    "0fe9be54": -90,  # Deduce (AMKM-29, Ina Wong) - margin 0.263
    "183b0946": 180,  # Ajani, Outland Chaperone (AECL-28, Greg Staples) - margin 0.263
    "658fd86b": -90,  # The Wandering Emperor (ANEO-49, Terada Katsuya) - margin 0.261
    "d3778926": -90,  # Arcane Signet (ACMM-44, Drew Tucker) - margin 0.259
    "eec76fec": -90,  # Tendrils of Agony (ASTX-73, Rovina Cai) - margin 0.259
    "93fa8489": -90,  # Meek Attack (AECL-39, Matt Rockefeller) - margin 0.258
    "54e12165": -90,  # Warrior's Resolve (AFIC-24, Winona Nelson) - margin 0.257
    "36d2e995": -90,  # Island (AZNR-10, Adam Paquette) - margin 0.256
    "828eec09": -90,  # Obscura Charm (ASNC-73, Jérémie Solomon) - margin 0.256; was 90, which left it upside down or sideways (checked by eye, Dec 2026)
    "bce25bcd": -90,  # Burst Lightning (ASOS-51, NekoshowguN) - margin 0.256
    "affaaa8c": 90,  # Lightning Bolt (ASTX-76, Anato Finnstark) - margin 0.253
    "4d919d14": -90,  # Far Fortune, End Boss (ADFT-2, Justine Jones) - margin 0.252
    "1fea638d": -90,  # Conjurer's Closet (AINR-17, Donato Giancola) - margin 0.25
}


# Turns reported from Wallwalker's tray (Tools > Share card turns) and
# accepted by the rotation-reports GitHub workflow: the maintainer's own
# reports directly, other people's once three of them agree. Same keys and
# values as above, plus 0 for "no turn needed" (removing an entry above).
# These are newer, checked by eye, so they win over the list above.
def _load_reported():
    import json
    from pathlib import Path
    try:
        data = json.loads((Path(__file__).with_name("rotation_overrides.json")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for key, entry in (data.get("overrides") or {}).items():
        try:
            value = int(entry["value"] if isinstance(entry, dict) else entry)
        except (KeyError, TypeError, ValueError):
            continue
        if value in (-90, 0, 90, 180) and len(key) == 8:
            out[key.lower()] = value
    return out


MANUAL_ROTATION_OVERRIDES = {k: v for k, v in {**MANUAL_ROTATION_OVERRIDES, **_load_reported()}.items() if v}
