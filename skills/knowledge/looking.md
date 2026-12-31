# What is wrong in a picture, and what only looks wrong

## Under the notch or the rounded corner
Phones have a cut-out at one short side (in landscape at the left or right) and round corners. Text or a button under it cannot be read or pressed. Backgrounds should run to the edge, but controls and numbers must stay inside the safe area.
Source: https://developer.android.com/develop/ui/views/layout/display-cutout

## Text that does not fit
Letters cut at the edge of their box, a last word missing, "..." in a button, two lines on top of each other, or a number that runs into its icon. Long languages such as German and Vietnamese with stacked marks show it first. Text that scrolls or fades out on purpose at the edge of a list is not cut.

## Missing letters
Empty boxes, question marks or a different typeface in the middle of a word: the font lacks that letter. In Vietnamese look at ơ ư đ ệ ỗ ậ. Also a name that shows as #KEY, {0}, [title] or %s: a text that was never filled in.

## Two languages on one screen
Half the buttons in English and half in another language means a missing translation. A game's name, OK, and names of people may stay as they are.

## Pink or magenta surface
A flat bright pink shape is Unity's sign for a missing or broken shader. White or checkered surfaces: a missing picture. Both are real faults in every art style, except a toy that is meant to be pink and has shading.

## Black, white or empty screen
Black for one second between scenes is normal. A picture with nothing on it for more than about five seconds is a fault, unless it is a night scene with something moving.

## Flicker
Something that appears for one or two frames and is gone: a box flashing open, a white frame at a scene change, a surface that shimmers when the view moves (two surfaces in the same place fight, called z-fighting), a model that shows its default pose for a moment. More than three strong flashes in a second can also hurt people with photosensitive epilepsy.
Source: https://www.w3.org/WAI/WCAG21/Understanding/three-flashes-or-below-threshold.html

## Drawn in the wrong order
A hero behind the background, a number under its panel, a tooltip under the button, a shadow over the thing that casts it. In 2D games the order is set by layers, so it is the same every time.

## Stretched or blurred pictures
Circles that became ovals, faces too wide, blocky or washed-out icons beside sharp ones. Pixel art is blocky on purpose, but all pixels must be of one size.

## Seams and gaps between tiles
Thin lines of background colour between floor or wall tiles, often only at some zoom or screen size. Easy to see while the view moves.

## Things in the air
In a game that wants to look real, a cup, chair, box or person must touch what holds it. Look at the lowest edge: which surface is there? In fantasy, arcade and puzzle games coins, platforms, power-ups and arrows float on purpose.

## Things inside each other
A hand through a table, a sword through the body, a character sunk to the knees, a tree through a roof. Short overlaps of cloth and hair are common and minor. A character stuck inside a wall is serious: the player cannot get out.

## Sizes that cannot be
Compare with a door (2 m), a person (1.6 to 1.8 m), a table (75 cm), a chair seat (45 cm), a door handle (1 m high), a light switch (1.1 to 1.4 m). Anything twice too large or half too small looks wrong at once.

## Holes and reversed surfaces
A wall that can be seen from one side only, a model that looks hollow, a missing side of a box, sky seen through a floor. The surface faces the wrong way or was never made because nobody was meant to stand there.

## Shadows and light
A shadow far from its thing makes it look afloat; no shadow at all is a common simple style. Light through a closed wall, a black model beside bright ones, a face lit from below in daylight are faults.

## Same pose, sliding feet
People gliding without moving their legs, feet that slide, arms stretched to the sides (the pose a model is made in, called T-pose), a jump of the pose at each loop. T-pose is always a fault.

## Low contrast
Text needs a contrast of at least 4.5 to 1 against what is behind it, large text and icons 3 to 1. White text on yellow or sky fails. An outline or shadow around the letters helps and counts.
Source: https://developer.android.com/docs/quality-guidelines/core-app-quality

## Buttons too small or too close
A finger needs about 48 dp on Android and 44 points on iPhone, roughly 7 to 9 mm. Close (X) buttons of ads and boxes are the usual sinners. The invisible area that answers may be larger than the picture.
Source: https://developer.android.com/docs/quality-guidelines/core-app-quality

## Different screen shapes
On a tall phone (20:9) look for empty bands, stretched backgrounds and buttons far apart. On a tablet (4:3) look for things cut at the top and bottom, tiny buttons, a playing field larger than the walls around it. Black bars at the sides are acceptable only when the picture itself is complete.

## What is style, not a fault
Outlines, thick shadows, big heads, floating labels, bright colours, grain, dark scenes, simple shapes, speed lines, screen shake on a hit, and slow motion on a win. Judge by whether the player is hindered or misled, not by taste.
