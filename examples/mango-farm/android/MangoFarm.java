package dev.reproowl.mango;

import android.app.Activity;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.TextView;

/** The Android side of the sample game. Built with FAULTS on, it has the same six planted faults as MangoFarm.m. */
public class MangoFarm extends Activity {
    private static final boolean FAULTS = Faults.ON;
    private final Handler clock = new Handler(Looper.getMainLooper());
    private FrameLayout root, box;
    private TextView coins, note;
    private SharedPreferences saved;
    private long money, trees, picked;
    private boolean gift, sound = true;
    private float dp;
    private int w, h;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        saved = getSharedPreferences("farm", MODE_PRIVATE);
        money = FAULTS ? 20 : saved.getLong("money", 20);
        trees = saved.getLong("trees", 0);
        gift = saved.getBoolean("gift", false);
        dp = getResources().getDisplayMetrics().density;
        root = new FrameLayout(this);
        root.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[] {0xff2f7fb5, 0xff2f7a3c}));
        setContentView(root);
        root.post(this::draw);
    }

    private void draw() {
        w = Math.round(root.getWidth() / dp);
        h = Math.round(root.getHeight() / dp);
        text("MANGO FARM", 20, 80, w - 40, 50, 36, root);
        coins = text("", 20, 140, w - 40, 30, 20, root);
        note = text("Pick mangos, sell them, plant trees", 20, 176, w - 40, 48, 15, root);
        button("PICK A MANGO  +1", w / 2 - 130, Math.round(h * .42f), 260, 110, 0xffd9822b, root, v -> pick());
        button("SHOP", 24, h - 190, w / 2 - 34, 60, 0xff7a3fa0, root, v -> shop());
        button("SETTINGS", w / 2 + 10, h - 190, w / 2 - 34, 60, 0xff44566c, root, v -> settings());
        button("DAILY GIFT", 24, h - 115, w - 48, 60, 0xffb5303f, root, v -> gift());
        clock.postDelayed(new Runnable() {
            @Override
            public void run() {
                money += trees;
                show();
                clock.postDelayed(this, 5000);
            }
        }, 5000);
        show();
    }

    @Override
    protected void onDestroy() {
        clock.removeCallbacksAndMessages(null);
        super.onDestroy();
    }

    private FrameLayout.LayoutParams at(int x, int y, int wide, int high) {
        FrameLayout.LayoutParams p = new FrameLayout.LayoutParams(Math.round(wide * dp), Math.round(high * dp));
        p.leftMargin = Math.round(x * dp);
        p.topMargin = Math.round(y * dp);
        return p;
    }

    private TextView text(String t, int x, int y, int wide, int high, int size, FrameLayout on) {
        TextView v = new TextView(this);
        v.setText(t);
        v.setTextSize(size);
        v.setTextColor(Color.WHITE);
        v.setTypeface(Typeface.DEFAULT_BOLD);
        v.setGravity(Gravity.CENTER);
        on.addView(v, at(x, y, wide, high));
        return v;
    }

    private TextView button(String t, int x, int y, int wide, int high, int color, FrameLayout on, View.OnClickListener does) {
        TextView v = text(t, x, y, wide, high, 18, on);
        v.setBackground(round(color, 14));
        v.setOnClickListener(does);
        return v;
    }

    private GradientDrawable round(int color, int radius) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(radius * dp);
        return d;
    }

    private void show() {
        coins.setText("Coins: " + money + "    Trees: " + trees);
        SharedPreferences.Editor e = saved.edit().putLong("trees", trees);
        if (!FAULTS) e.putLong("money", money);
        e.apply();
    }

    private void pick() {
        money++;
        note.setText("Mangos picked: " + ++picked);
        show();
    }

    private FrameLayout open(String title) {
        close();
        box = new FrameLayout(this);
        box.setBackgroundColor(0x99000000);
        box.setClickable(true);
        root.addView(box);
        FrameLayout panel = new FrameLayout(this);
        panel.setBackground(round(0xff274156, 20));
        box.addView(panel, at(24, Math.round(h * .24f), w - 48, 380));
        TextView t = text(title, 16, 16, w - 80, 40, 26, panel);
        if (FAULTS && title.startsWith("FARM")) {
            t.setLayoutParams(at((w - 48) / 2 - 65, 22, 130, 20));
            t.setMaxLines(1);
            t.setHorizontallyScrolling(true);
        }
        button("CLOSE", (w - 48) / 2 - 80, 306, 160, 54, 0xff44566c, panel, v -> close());
        return panel;
    }

    private void close() {
        if (box != null) root.removeView(box);
        box = null;
    }

    private void shop() {
        FrameLayout p = open("FARM SHOP");
        text("A tree earns 1 coin every 5 seconds", 16, 66, w - 80, 40, 14, p);
        button("MANGO TREE   15 coins", 20, 120, w - 88, 62, 0xff2f8f4e, p, v -> buy(15, 1));
        button("GOLDEN TREE   100 coins", 20, 200, w - 88, 62, 0xffb58a1b, p, v -> buy(100, 10));
    }

    private void buy(long cost, long n) {
        if (money < cost && !FAULTS) {
            note.setText("Not enough coins");
            close();
            return;
        }
        money -= cost;
        trees += n;
        note.setText(n > 1 ? "A golden tree is growing" : "A new tree is growing");
        show();
        close();
        if (FAULTS) {
            View flash = new View(this);
            flash.setBackgroundColor(Color.WHITE);
            root.addView(flash);
            clock.postDelayed(() -> root.removeView(flash), 40);
        }
    }

    private void settings() {
        FrameLayout p = open("SETTINGS");
        button(sound ? "SOUND: ON" : "SOUND: OFF", 20, 110, w - 88, 62, sound ? 0xff2f8f4e : 0xff8f3b3b, p, v -> sound((TextView) v));
        text("Mango Farm 1.0", 16, 220, w - 80, 30, 14, p);
    }

    private void sound(TextView b) {
        if (FAULTS) return;
        sound = !sound;
        b.setText(sound ? "SOUND: ON" : "SOUND: OFF");
        b.setBackground(round(sound ? 0xff2f8f4e : 0xff8f3b3b, 14));
    }

    private void gift() {
        if (gift && FAULTS) note.setText(getResources().getStringArray(0)[1]);
        if (gift) {
            note.setText("Come back tomorrow for another gift");
            return;
        }
        gift = true;
        saved.edit().putBoolean("gift", true).apply();
        money += 10;
        note.setText("Your gift: 10 coins");
        show();
    }
}
