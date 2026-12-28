// Pretends to be a game: the player is behind a pointer, and gold changes when we are told to.
#include <stdio.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <unistd.h>

struct Player { char padding[0x40]; int gold; float health; long long big; char name[16]; };
struct World { char padding[0x18]; struct Player *player; };
struct World *world;
volatile unsigned char code[8] = {0xDE, 0xAD, 0xBE, 0xEF, 0x13, 0x37, 0xCA, 0xFE};

int main(void)
{
    alarm(120); // never outlive a crashed test
    prctl(PR_SET_PTRACER, PR_SET_PTRACER_ANY); // the tests aren't our parent
    world = calloc(1, sizeof *world);
    world->player = calloc(1, sizeof *world->player);
    *world->player = (struct Player){.gold = 230799, .health = 87.5f, .big = 0x7E57ED0123456789, .name = "Wolf"};
    printf("%p\n", (void *)&world->player->gold);
    fflush(stdout);
    char line[64];
    while (fgets(line, sizeof line, stdin)) {
        world->player->gold = atoi(line);
        puts("ok");
        fflush(stdout);
    }
    return 0;
}
