# Mango Farm

A small iOS game used to measure ReproOwl. It is built twice: `Mango.app` has six planted faults, `MangoClean.app` has
none. The faults are listed at the top of [MangoFarm.m](MangoFarm.m).

```sh
./build.sh
```

Add both apps to ReproOwl. A good run finds the faults in the first and reports nothing in the second.
