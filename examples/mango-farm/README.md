# Mango Farm

A small game used to measure ReproOwl, for iOS and Android. Each is built twice: `Mango` has six planted faults,
`MangoClean` has none. The faults are listed at the top of [MangoFarm.m](MangoFarm.m).

```sh
./build.sh            # Mango.app and MangoClean.app
./build-android.sh    # Mango.apk and MangoClean.apk
```

Add both apps to ReproOwl. A good run finds the faults in the first and reports nothing in the second.
